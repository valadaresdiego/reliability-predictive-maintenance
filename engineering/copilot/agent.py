"""O copiloto: loop de ferramentas sobre os marts, com verificacao de aterramento.

O modelo nao calcula e nao lembra numero. Ele escolhe qual ferramenta chamar,
le o resultado e escreve a explicacao -- e `grounding.verificar` confere depois,
mecanicamente, se algum numero da resposta nao tem origem em resultado de
ferramenta.

Roda contra Ollama local ou Groq (ver `providers.py`), pelo formato de tool
calling da OpenAI. Tudo que precisa de rede esta em UMA funcao: as ferramentas
(`tools.py`) e a verificacao (`grounding.py`) sao Python puro sobre os marts, e
a suite exercita o loop inteiro com um cliente falso.

## Por que o loop e escrito a mao

O SDK da Anthropic tem um `tool_runner` que faz este laco. O cliente OpenAI nao
tem equivalente, e escrever o laco a mao acabou sendo a decisao certa por outro
motivo: **modelo aberto de 14B erra o protocolo de ferramenta de um jeito que
modelo de fronteira nao erra.** As tres defesas de `_executar` -- argumento com
JSON malformado, nome de ferramenta inexistente, excecao dentro da ferramenta --
existem porque cada uma dessas falhas deve voltar ao modelo como texto de erro
que ele pode corrigir, nao subir como excecao e derrubar a resposta.

A quarta defesa e `_ja_chamado`: modelo pequeno repete a mesma chamada em laco.
Sem isso ele gasta o teto de iteracoes repetindo `resumo_da_frota()` e termina
sem responder.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from engineering.common.logging_utils import get_logger
from engineering.copilot import grounding, providers
from engineering.copilot.schema import catalogo
from engineering.copilot.tools import FERRAMENTAS

logger = get_logger(__name__)

MAX_TOKENS = 2000
MAX_ITERACOES = 8

# Zero de proposito: a resposta e sobre numero de operacao industrial. Variar a
# formulacao nao tem valor aqui, e temperatura alta aumenta invencao de numero
# -- que e exatamente o que a verificacao de aterramento existe para pegar.
TEMPERATURA = 0.0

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

Como trabalhar:

1. Chame a ferramenta ANTES de escrever a resposta. Nao antecipe o resultado.
2. Use apenas as ferramentas listadas, com os nomes de argumento exatos.
3. Uma chamada por informacao que falta. Nao repita uma chamada ja feita: o
   resultado anterior continua valendo nesta conversa.
4. Quando ja tiver os numeros, escreva a resposta final em texto, sem chamar
   mais nada.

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

# Enviado quando o loop bate o teto de iteracoes: forca uma resposta final com o
# que ja foi coletado, em vez de devolver texto vazio ao usuario.
PEDIDO_DE_FECHAMENTO = (
    "Pare de chamar ferramentas e responda agora, usando apenas os resultados "
    "que ja estao nesta conversa. Se faltar informacao, diga o que falta."
)

ESQUEMAS, MAPA_DE_FERRAMENTAS = catalogo(FERRAMENTAS)


@dataclass
class Chamada:
    """Uma chamada de ferramenta e o que ela devolveu."""

    ferramenta: str
    argumentos: dict[str, Any]
    resultado: Any = None
    erro: str | None = None
    # Chamada identica a uma ja feita nesta conversa: nao foi executada de novo.
    repetida: bool = False

    @property
    def ok(self) -> bool:
        return self.erro is None


@dataclass
class Resposta:
    """Resposta do copiloto, com o rastro que a torna auditavel."""

    texto: str
    chamadas: list[Chamada] = field(default_factory=list)
    resultados: list[Any] = field(default_factory=list)
    veredito: grounding.Veredito | None = None
    iteracoes: int = 0
    provedor: str = ""
    modelo: str = ""

    @property
    def confiavel(self) -> bool:
        """Sem numero suspeito. Nao garante que o numero certo foi usado."""
        return self.veredito is None or self.veredito.aterrado


def _argumentos(bruto: Any) -> dict[str, Any]:
    """Normaliza os argumentos de uma tool call.

    O formato OpenAI manda `arguments` como STRING de JSON, mas o Ollama as
    vezes ja devolve dict. Aceitar os dois evita um erro que dependeria de qual
    servidor esta atendendo.
    """
    if isinstance(bruto, dict):
        return bruto
    if not bruto:
        return {}
    return json.loads(bruto)


def _executar(nome: str, bruto: Any, anteriores: list[Chamada]) -> Chamada:
    """Executa uma ferramenta, transformando qualquer falha em erro devolvivel.

    Nada aqui levanta: o modelo precisa RECEBER o erro para poder corrigir a
    chamada. Uma excecao subindo daqui derrubaria a resposta inteira por causa
    de um argumento errado que o modelo consertaria na iteracao seguinte.

    A checagem de repeticao acontece DEPOIS de resolver os argumentos e ANTES de
    invocar: e a ordem que evita rodar a mesma consulta duas vezes.
    """
    try:
        argumentos = _argumentos(bruto)
    except (json.JSONDecodeError, TypeError) as erro:
        return Chamada(nome, {}, erro=f"Argumentos nao sao JSON valido: {erro}. Chame de novo com JSON correto.")

    funcao = MAPA_DE_FERRAMENTAS.get(nome)
    if funcao is None:
        disponiveis = ", ".join(sorted(MAPA_DE_FERRAMENTAS))
        return Chamada(nome, argumentos, erro=f"Ferramenta '{nome}' nao existe. Disponiveis: {disponiveis}.")

    if any(a.ferramenta == nome and a.argumentos == argumentos for a in anteriores):
        return Chamada(nome, argumentos, repetida=True)

    try:
        return Chamada(nome, argumentos, resultado=funcao(**argumentos))
    except TypeError as erro:
        # Argumento a mais, a menos, ou com nome errado.
        return Chamada(nome, argumentos, erro=f"Argumentos invalidos para '{nome}': {erro}")
    except Exception as erro:  # noqa: BLE001 - o modelo precisa saber que falhou
        logger.warning("Ferramenta %s falhou: %s", nome, erro)
        return Chamada(nome, argumentos, erro=f"A consulta falhou: {erro}")


def _serializar(chamada: Chamada) -> str:
    """O que volta para o modelo como conteudo do `role: tool`."""
    payload = {"erro": chamada.erro} if chamada.erro else chamada.resultado
    return json.dumps(payload, ensure_ascii=False, default=str)


def _bloco_de_tool_call(tc: Any) -> dict[str, Any]:
    """Reconstroi a tool call como dict, para reenviar no historico."""
    return {
        "id": tc.id,
        "type": "function",
        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
    }


def responder(
    pergunta: str,
    cliente: Any = None,
    historico: list | None = None,
    provedor: providers.Provedor | None = None,
) -> Resposta:
    """Responde uma pergunta sobre a frota, chamando ferramentas conforme precisa.

    Args:
        pergunta: A pergunta do usuario.
        cliente: Cliente compativel com OpenAI. Se omitido, sai de `providers`.
        historico: Turnos anteriores, para conversa de varios passos.
        provedor: Provedor ja resolvido. Se omitido, e detectado.
    """
    if cliente is None:
        provedor = provedor or providers.detectar()
        cliente = providers.criar_cliente(provedor)
        logger.info("Copiloto usando %s", provedor.descricao())

    mensagens: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        *(historico or []),
        {"role": "user", "content": pergunta},
    ]

    resposta = Resposta(
        texto="",
        provedor=provedor.nome if provedor else "",
        modelo=provedor.modelo if provedor else "",
    )
    texto_final = ""
    fechando = False

    while resposta.iteracoes < MAX_ITERACOES:
        resposta.iteracoes += 1

        # No fechamento as ferramentas somem da requisicao: e o unico jeito
        # portavel de garantir que a ultima chamada devolva texto.
        argumentos_da_chamada: dict[str, Any] = {
            "model": resposta.modelo,
            "messages": mensagens,
            "max_tokens": MAX_TOKENS,
            "temperature": TEMPERATURA,
        }
        if not fechando:
            argumentos_da_chamada |= {"tools": ESQUEMAS, "tool_choice": "auto"}

        mensagem = cliente.chat.completions.create(**argumentos_da_chamada).choices[0].message

        # So substitui o texto se veio texto: um turno que so chama ferramenta
        # traz `content` vazio, e perder o texto anterior nao ajudaria ninguem.
        if conteudo := (getattr(mensagem, "content", None) or "").strip():
            texto_final = conteudo

        chamadas = list(getattr(mensagem, "tool_calls", None) or [])
        if not chamadas:
            break

        mensagens.append(
            {
                "role": "assistant",
                "content": getattr(mensagem, "content", None) or "",
                "tool_calls": [_bloco_de_tool_call(tc) for tc in chamadas],
            }
        )

        for tc in chamadas:
            chamada = _executar(tc.function.name, tc.function.arguments, resposta.chamadas)
            if chamada.repetida:
                # Nao reexecuta a consulta, mas responde ao modelo -- toda tool
                # call precisa de um `role: tool` correspondente ou a proxima
                # requisicao e rejeitada.
                devolvido = json.dumps(
                    {"aviso": "Esta chamada ja foi feita nesta conversa. Use o resultado anterior."},
                    ensure_ascii=False,
                )
            else:
                resposta.chamadas.append(chamada)
                if chamada.ok:
                    resposta.resultados.append(chamada.resultado)
                devolvido = _serializar(chamada)

            mensagens.append({"role": "tool", "tool_call_id": tc.id, "content": devolvido})

        if resposta.iteracoes >= MAX_ITERACOES - 1 and not fechando:
            logger.warning("Copiloto perto do teto de %d iteracoes; pedindo fechamento.", MAX_ITERACOES)
            mensagens.append({"role": "user", "content": PEDIDO_DE_FECHAMENTO})
            fechando = True

    resposta.texto = texto_final
    resposta.veredito = grounding.verificar(resposta.texto, resposta.resultados, pergunta)

    if not resposta.veredito.aterrado:
        logger.warning("Numeros sem origem em ferramenta: %s", resposta.veredito.resumo)

    return resposta


def formatar_rastro(resposta: Resposta) -> str:
    """Rastro legivel das ferramentas chamadas, para exibir ao lado da resposta."""
    if not resposta.chamadas:
        return "Nenhuma ferramenta foi chamada."
    linhas = []
    for i, chamada in enumerate(resposta.chamadas, 1):
        args = ", ".join(f"{k}={v!r}" for k, v in chamada.argumentos.items() if v is not None)
        linha = f"{i}. `{chamada.ferramenta}({args})`"
        if not chamada.ok:
            linha += f" -- **falhou:** {chamada.erro}"
        linhas.append(linha)
    return "\n".join(linhas)
