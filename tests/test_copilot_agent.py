"""Testa o loop do copiloto com um cliente falso no formato OpenAI.

O que importa aqui nao e a rede -- e o que o loop FAZ com o que volta: se junta
os resultados de ferramenta, se monta o historico que a proxima requisicao
espera, se roda a verificacao de aterramento, se para quando deve, e se aguenta
os erros de protocolo que modelo pequeno comete.

Essa ultima parte e a diferenca em relacao a versao anterior deste arquivo, que
testava um modelo de fronteira. `qwen2.5:14b` erra o protocolo: manda JSON
malformado em `arguments`, inventa nome de ferramenta, repete a mesma chamada em
laco. Cada uma dessas falhas tem um teste, porque nenhuma delas pode virar
excecao -- todas tem que voltar ao modelo como texto que ele possa corrigir.

O cliente falso imita so o que `responder()` consome:
`cliente.chat.completions.create(...)` devolvendo `.choices[0].message` com
`.content` e `.tool_calls`. Imitar mais tornaria o teste fragil a mudancas do
SDK que nao nos afetam.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from engineering.copilot import agent, providers


@dataclass
class _Funcao:
    name: str
    arguments: Any


@dataclass
class _ToolCall:
    function: _Funcao
    id: str = "call_1"
    type: str = "function"


@dataclass
class _Mensagem:
    content: str | None = None
    tool_calls: list[_ToolCall] = field(default_factory=list)


@dataclass
class _Escolha:
    message: _Mensagem


@dataclass
class _Completion:
    choices: list[_Escolha]


class _ClienteFalso:
    """Devolve os turnos na ordem; repete o ultimo se o loop pedir mais."""

    def __init__(self, turnos: list[_Mensagem]):
        self._turnos = turnos
        self.requisicoes: list[dict[str, Any]] = []
        cliente = self

        class _Completions:
            def create(self, **kwargs):
                indice = min(len(cliente.requisicoes), len(cliente._turnos) - 1)
                cliente.requisicoes.append(kwargs)
                return _Completion([_Escolha(cliente._turnos[indice])])

        class _Chat:
            completions = _Completions()

        self.chat = _Chat()

    @property
    def mensagens_enviadas(self) -> list[dict[str, Any]]:
        """O historico da ULTIMA requisicao -- o que o provedor de fato recebeu."""
        return self.requisicoes[-1]["messages"]


def _chama(nome: str, argumentos: Any, id_da_chamada: str = "call_1") -> _Mensagem:
    bruto = argumentos if isinstance(argumentos, str) else json.dumps(argumentos)
    return _Mensagem(tool_calls=[_ToolCall(_Funcao(nome, bruto), id=id_da_chamada)])


def _responde(texto: str) -> _Mensagem:
    return _Mensagem(content=texto)


@pytest.fixture
def ferramenta_falsa(monkeypatch: pytest.MonkeyPatch):
    """Substitui o mapa de ferramentas por uma funcao previsivel, sem banco."""

    def eco(asset_id: str, extra: int = 1) -> dict:
        return {"asset_id": asset_id, "rul_previsto_ciclos": 12.5, "extra": extra}

    monkeypatch.setattr(agent, "MAPA_DE_FERRAMENTAS", {"eco": eco})
    return eco


class TestLoop:
    def test_junta_chamadas_e_resultados(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("eco", {"asset_id": "EQ-001"}), _responde("O RUL previsto e de 12,5 ciclos.")])
        r = agent.responder("Como esta o EQ-001?", cliente=cliente)

        assert r.texto == "O RUL previsto e de 12,5 ciclos."
        assert [(c.ferramenta, c.argumentos) for c in r.chamadas] == [("eco", {"asset_id": "EQ-001"})]
        assert r.resultados == [{"asset_id": "EQ-001", "rul_previsto_ciclos": 12.5, "extra": 1}]
        assert r.iteracoes == 2

    def test_monta_o_historico_que_a_api_exige(self, ferramenta_falsa) -> None:
        """Toda tool call precisa de um `role: tool` com o mesmo id, ou da 400."""
        cliente = _ClienteFalso([_chama("eco", {"asset_id": "EQ-001"}, id_da_chamada="call_9"), _responde("pronto")])
        agent.responder("...", cliente=cliente)

        papeis = [m["role"] for m in cliente.mensagens_enviadas]
        assert papeis == ["system", "user", "assistant", "tool"]

        assistente, ferramenta = cliente.mensagens_enviadas[2], cliente.mensagens_enviadas[3]
        assert assistente["tool_calls"][0]["id"] == "call_9"
        assert ferramenta["tool_call_id"] == "call_9"
        assert json.loads(ferramenta["content"])["rul_previsto_ciclos"] == 12.5

    def test_manda_as_ferramentas_e_o_sistema(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_responde("ok")])
        agent.responder("oi", cliente=cliente)
        enviado = cliente.requisicoes[0]

        assert enviado["messages"][0]["role"] == "system"
        assert enviado["tool_choice"] == "auto"
        assert {e["function"]["name"] for e in enviado["tools"]} == {
            "consultar_ativo",
            "fila_de_manutencao",
            "resumo_da_frota",
            "comparar_com_pares",
            "historico_mensal",
        }

    def test_temperatura_zero(self, ferramenta_falsa) -> None:
        """Numero de operacao industrial nao se beneficia de variacao."""
        cliente = _ClienteFalso([_responde("ok")])
        agent.responder("oi", cliente=cliente)
        assert cliente.requisicoes[0]["temperature"] == 0.0

    def test_usa_o_modelo_do_provedor(self, ferramenta_falsa) -> None:
        provedor = providers.Provedor("ollama", "http://x/v1", "k", "qwen2.5:14b", 30.0)
        cliente = _ClienteFalso([_responde("ok")])
        r = agent.responder("oi", cliente=cliente, provedor=provedor)

        assert cliente.requisicoes[0]["model"] == "qwen2.5:14b"
        assert (r.provedor, r.modelo) == ("ollama", "qwen2.5:14b")

    def test_passa_o_historico_adiante(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_responde("ok")])
        historico = [{"role": "user", "content": "anterior"}, {"role": "assistant", "content": "resposta"}]
        agent.responder("nova", cliente=cliente, historico=historico)

        mensagens = cliente.mensagens_enviadas
        assert [m["content"] for m in mensagens[1:]] == ["anterior", "resposta", "nova"]

    def test_para_no_teto_e_pede_fechamento(self, monkeypatch: pytest.MonkeyPatch, ferramenta_falsa) -> None:
        """Sem teto, um modelo em laco consumiria o orcamento em silencio."""
        monkeypatch.setattr(agent, "MAX_ITERACOES", 3)
        # Argumento diferente a cada turno para nao cair na guarda de repeticao.
        turnos = [_chama("eco", {"asset_id": f"EQ-{i}"}) for i in range(10)]
        cliente = _ClienteFalso(turnos)
        r = agent.responder("...", cliente=cliente)

        assert r.iteracoes == 3
        assert agent.PEDIDO_DE_FECHAMENTO in [m.get("content") for m in cliente.mensagens_enviadas]
        # Na requisicao de fechamento as ferramentas somem: e o unico jeito
        # portavel de garantir que a ultima resposta venha em texto.
        assert "tools" not in cliente.requisicoes[-1]

    def test_texto_de_turno_com_ferramenta_nao_e_perdido(self, ferramenta_falsa) -> None:
        """Modelo pequeno as vezes escreve e chama ferramenta no mesmo turno."""
        com_texto = _chama("eco", {"asset_id": "EQ-001"})
        com_texto.content = "Vou consultar."
        cliente = _ClienteFalso([com_texto, _Mensagem(content=None)])
        r = agent.responder("...", cliente=cliente)
        assert r.texto == "Vou consultar."


class TestErrosDeProtocolo:
    """Modelo de 14B erra o protocolo. Nenhum desses erros pode virar excecao."""

    def test_json_malformado_vira_erro_devolvivel(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("eco", '{"asset_id": '), _responde("desculpe")])
        r = agent.responder("...", cliente=cliente)

        assert not r.chamadas[0].ok
        assert "JSON" in r.chamadas[0].erro
        devolvido = json.loads(cliente.mensagens_enviadas[-1]["content"])
        assert "erro" in devolvido

    def test_ferramenta_inexistente_lista_as_reais(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("consultar_frota_inteira", {}), _responde("desculpe")])
        r = agent.responder("...", cliente=cliente)

        assert not r.chamadas[0].ok
        assert "eco" in r.chamadas[0].erro

    def test_argumento_com_nome_errado_nao_derruba(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("eco", {"asset": "EQ-001"}), _responde("desculpe")])
        r = agent.responder("...", cliente=cliente)

        assert not r.chamadas[0].ok
        assert "Argumentos invalidos" in r.chamadas[0].erro

    def test_excecao_na_ferramenta_volta_como_texto(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def quebra(asset_id: str) -> dict:
            raise ValueError("conexao caiu")

        monkeypatch.setattr(agent, "MAPA_DE_FERRAMENTAS", {"quebra": quebra})
        cliente = _ClienteFalso([_chama("quebra", {"asset_id": "EQ-001"}), _responde("nao consegui consultar")])
        r = agent.responder("...", cliente=cliente)

        assert not r.chamadas[0].ok
        assert "conexao caiu" in r.chamadas[0].erro
        assert r.texto == "nao consegui consultar"

    def test_resultado_de_erro_nao_entra_no_aterramento(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Numero de mensagem de erro nao pode servir de origem para o texto."""

        def quebra(asset_id: str) -> dict:
            raise ValueError("codigo 4242")

        monkeypatch.setattr(agent, "MAPA_DE_FERRAMENTAS", {"quebra": quebra})
        cliente = _ClienteFalso([_chama("quebra", {"asset_id": "EQ-001"}), _responde("O RUL e de 4242 ciclos.")])
        r = agent.responder("...", cliente=cliente)

        assert r.resultados == []
        assert not r.confiavel

    def test_chamada_repetida_nao_reexecuta(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Modelo pequeno repete a mesma chamada em laco ate estourar o teto."""
        execucoes = []

        def contando(asset_id: str) -> dict:
            execucoes.append(asset_id)
            return {"asset_id": asset_id}

        monkeypatch.setattr(agent, "MAPA_DE_FERRAMENTAS", {"contando": contando})
        cliente = _ClienteFalso(
            [
                _chama("contando", {"asset_id": "EQ-001"}),
                _chama("contando", {"asset_id": "EQ-001"}),
                _responde("pronto"),
            ]
        )
        r = agent.responder("...", cliente=cliente)

        assert execucoes == ["EQ-001"]
        assert len(r.chamadas) == 1
        # Mesmo sem reexecutar, a tool call recebe resposta: sem isso a
        # requisicao seguinte seria rejeitada por tool_call sem par.
        assert json.loads(cliente.mensagens_enviadas[-1]["content"])["aviso"].startswith("Esta chamada ja foi feita")

    def test_argumentos_como_dict_sao_aceitos(self, ferramenta_falsa) -> None:
        """O Ollama as vezes devolve `arguments` ja como dict, nao como string."""
        cliente = _ClienteFalso([_chama("eco", {"asset_id": "EQ-001"}), _responde("ok")])
        cliente._turnos[0].tool_calls[0].function.arguments = {"asset_id": "EQ-001"}
        r = agent.responder("...", cliente=cliente)
        assert r.chamadas[0].ok


class TestAterramentoNoLoop:
    def test_resposta_aterrada_e_marcada_confiavel(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("eco", {"asset_id": "EQ-001"}), _responde("RUL de 12,5 ciclos.")])
        r = agent.responder("...", cliente=cliente)
        assert r.confiavel and r.veredito.aterrado

    def test_numero_inventado_e_sinalizado(self, ferramenta_falsa) -> None:
        """O caso que justifica o subsistema inteiro."""
        cliente = _ClienteFalso(
            [_chama("eco", {"asset_id": "EQ-001"}), _responde("RUL de 12,5 ciclos, custo de R$ 777.777.")]
        )
        r = agent.responder("...", cliente=cliente)

        assert not r.confiavel
        assert 777777.0 in [s.valor for s in r.veredito.suspeitos]

    def test_resposta_sem_ferramenta_nenhuma_e_toda_suspeita(self, ferramenta_falsa) -> None:
        """Modelo respondendo de memoria e o pior caso, e tem que aparecer."""
        cliente = _ClienteFalso([_responde("A frota tem 300 ativos e MTBF de 400 dias.")])
        r = agent.responder("...", cliente=cliente)

        assert not r.confiavel
        assert len(r.veredito.suspeitos) == 2


class TestRastro:
    def test_formata_as_chamadas_para_leitura(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("eco", {"asset_id": "EQ-001", "extra": 5}), _responde("ok")])
        rastro = agent.formatar_rastro(agent.responder("...", cliente=cliente))

        assert "eco" in rastro and "asset_id='EQ-001'" in rastro

    def test_chamada_que_falhou_aparece_como_falha(self, ferramenta_falsa) -> None:
        cliente = _ClienteFalso([_chama("nao_existe", {}), _responde("ok")])
        rastro = agent.formatar_rastro(agent.responder("...", cliente=cliente))
        assert "falhou" in rastro

    def test_sem_chamada_diz_isso(self, ferramenta_falsa) -> None:
        r = agent.responder("...", cliente=_ClienteFalso([_responde("ok")]))
        assert agent.formatar_rastro(r) == "Nenhuma ferramenta foi chamada."


class TestPrompt:
    def test_o_sistema_probe_estimativa(self) -> None:
        """A regra central precisa estar no prompt, nao so na verificacao."""
        assert "Nunca estime" in agent.SYSTEM

    def test_o_sistema_explica_o_teto_do_rul(self) -> None:
        """Sem isso o modelo trata 125 como previsao exata."""
        assert "125" in agent.SYSTEM

    def test_o_sistema_proibe_aritmetica_propria(self) -> None:
        assert "media" in agent.SYSTEM.lower()

    def test_o_sistema_manda_chamar_antes_de_responder(self) -> None:
        """Modelo pequeno antecipa o resultado se nao for instruido a esperar."""
        assert "ANTES de escrever a resposta" in agent.SYSTEM
