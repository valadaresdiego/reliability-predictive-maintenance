"""O copiloto: loop de ferramentas sobre os marts, com verificacao de aterramento.

O modelo nao calcula e nao lembra numero. Ele escolhe qual ferramenta chamar,
le o resultado e escreve a explicacao -- e `grounding.verificar` confere depois,
mecanicamente, se algum numero da resposta nao tem origem em resultado de
ferramenta.

A separacao entre `responder()` e o resto do modulo e deliberada: tudo que
precisa de rede esta em UMA funcao fina. As ferramentas
(`engineering/copilot/tools.py`) e a verificacao
(`engineering/copilot/grounding.py`) sao Python puro sobre os marts, entao a
maior parte deste subsistema e testavel sem chave de API -- e a suite cobre o
loop com um cliente falso.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from engineering.common.logging_utils import get_logger
from engineering.copilot import grounding
from engineering.copilot.tools import FERRAMENTAS

logger = get_logger(__name__)

MODELO = "claude-opus-5"
MAX_TOKENS = 8000
MAX_ITERACOES = 8

SYSTEM = """Voce e um copiloto de manutencao preditiva de uma operacao de oleo e gas.
Responde a equipe de manutencao e confiabilidade sobre a frota de ativos.

REGRA ABSOLUTA: voce nao sabe nenhum numero sobre esta frota. Todo valor que
aparecer na sua resposta -- RUL, custo, MTBF, contagem de ativos, posicao na
fila -- tem que ter vindo de uma chamada de ferramenta nesta conversa. Se voce
nao tem o numero, chame a ferramenta. Se a ferramenta nao devolve, diga que nao
sabe. Nunca estime, nunca interpole, nunca complete a partir do que e tipico.

Isso e verificado automaticamente depois de cada resposta: um numero sem origem
em resultado de ferramenta e sinalizado ao usuario.

Nao some, nao tire media e nao calcule porcentagem por conta propria. Se o
usuario pede um agregado, chame `resumo_da_frota` com o recorte -- ela recalcula
as razoes a partir das somas brutas, que e diferente de somar as razoes.

Sobre o dominio, para voce interpretar o que le:

- `rul_previsto_ciclos` tem TETO de 125. Um ativo com 125 significa "muita
  folga", nao exatamente 125 ciclos. Nao trate 125 como previsao precisa.
- A fila vem ordenada por `posicao` (priority_rank), calculada no dbt a partir
  de uma matriz risco x criticidade. Voce nao recalcula prioridade; voce a le.
- `alarme_de_anomalia` e um sinal INDEPENDENTE do RUL: vem de um detector de
  anomalia, nao do modelo de regressao. Quando os dois concordam, e evidencia
  mais forte; quando discordam, vale dizer isso ao usuario.
- Faixa de risco: baixo, medio, alto, critico. Um alarme ativo escala a faixa
  em um nivel.

Responda em portugues do Brasil, direto, no tom de quem fala com engenheiro de
manutencao. Sem preambulo. Quando a resposta envolve priorizacao, diga o porque
-- qual sinal levou aquele ativo para o topo."""


class ClienteAnthropic(Protocol):
    """Superficie minima que o copiloto usa. Existe para o teste poder substituir."""

    @property
    def beta(self) -> Any: ...


@dataclass
class Resposta:
    """Resposta do copiloto, com o rastro que a torna auditavel."""

    texto: str
    chamadas: list[dict[str, Any]] = field(default_factory=list)
    resultados: list[Any] = field(default_factory=list)
    veredito: grounding.Veredito | None = None
    iteracoes: int = 0

    @property
    def confiavel(self) -> bool:
        """Sem numero suspeito. Nao garante que o numero certo foi usado."""
        return self.veredito is None or self.veredito.aterrado


def _texto_de(mensagem: Any) -> str:
    partes = [b.text for b in getattr(mensagem, "content", []) if getattr(b, "type", None) == "text"]
    return "\n".join(p for p in partes if p).strip()


def _chamadas_de(mensagem: Any) -> list[dict[str, Any]]:
    return [
        {"ferramenta": b.name, "argumentos": dict(b.input)}
        for b in getattr(mensagem, "content", [])
        if getattr(b, "type", None) == "tool_use"
    ]


def _resultados_de(resposta_de_ferramenta: Any) -> list[Any]:
    """Extrai os payloads dos blocos tool_result devolvidos pelo runner."""
    if resposta_de_ferramenta is None:
        return []
    conteudo = resposta_de_ferramenta.get("content", []) if isinstance(resposta_de_ferramenta, dict) else []
    extraidos = []
    for bloco in conteudo:
        if not isinstance(bloco, dict) or bloco.get("type") != "tool_result":
            continue
        payload = bloco.get("content")
        if isinstance(payload, list):
            for parte in payload:
                if isinstance(parte, dict) and parte.get("type") == "text":
                    extraidos.append(parte.get("text"))
        else:
            extraidos.append(payload)
    return extraidos


def responder(pergunta: str, cliente: ClienteAnthropic | None = None, historico: list | None = None) -> Resposta:
    """Responde uma pergunta sobre a frota, chamando ferramentas conforme precisa.

    Args:
        pergunta: A pergunta do usuario.
        cliente: Cliente Anthropic. Se omitido, e construido do ambiente.
        historico: Turnos anteriores, para conversa de varios passos.
    """
    if cliente is None:
        import anthropic

        cliente = anthropic.Anthropic()

    mensagens = list(historico or []) + [{"role": "user", "content": pergunta}]

    runner = cliente.beta.messages.tool_runner(
        model=MODELO,
        max_tokens=MAX_TOKENS,
        # Adaptativo: a pergunta pode exigir varias ferramentas encadeadas
        # ("compare o pior ativo da BR02 com os pares dele"), e o modelo precisa
        # planejar a sequencia antes de comecar a chamar.
        thinking={"type": "adaptive"},
        system=SYSTEM,
        tools=list(FERRAMENTAS),
        messages=mensagens,
    )

    resposta = Resposta(texto="")
    ultima = None
    for mensagem in runner:
        ultima = mensagem
        resposta.iteracoes += 1
        resposta.chamadas.extend(_chamadas_de(mensagem))
        resposta.resultados.extend(_resultados_de(runner.generate_tool_call_response()))

        if resposta.iteracoes >= MAX_ITERACOES:
            logger.warning("Copiloto atingiu %d iteracoes; interrompendo o loop.", MAX_ITERACOES)
            break

    resposta.texto = _texto_de(ultima) if ultima is not None else ""
    resposta.veredito = grounding.verificar(resposta.texto, resposta.resultados)

    if not resposta.veredito.aterrado:
        logger.warning("Numeros sem origem em ferramenta: %s", resposta.veredito.resumo)

    return resposta


def formatar_rastro(resposta: Resposta) -> str:
    """Rastro legivel das ferramentas chamadas, para exibir ao lado da resposta."""
    if not resposta.chamadas:
        return "Nenhuma ferramenta foi chamada."
    linhas = []
    for i, chamada in enumerate(resposta.chamadas, 1):
        args = ", ".join(f"{k}={v!r}" for k, v in chamada["argumentos"].items() if v is not None)
        linhas.append(f"{i}. `{chamada['ferramenta']}({args})`")
    return "\n".join(linhas)


def _json_seguro(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, indent=2, default=str)
