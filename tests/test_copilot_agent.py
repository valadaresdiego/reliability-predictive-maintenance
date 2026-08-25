"""Testa o loop do copiloto com um cliente falso.

Sem chave de API nao da para exercitar a chamada real, mas o que importa aqui
nao e a rede: e o que o loop FAZ com o que volta -- se junta os resultados de
ferramenta, se roda a verificacao de aterramento, se para quando deve, e se
sinaliza a resposta quando um numero nao tem origem.

O cliente falso imita a superficie que `responder()` usa: `tool_runner(...)`
devolvendo um iteravel de mensagens com blocos `.content`, mais
`generate_tool_call_response()`. E deliberadamente pequeno -- imitar mais do que
o codigo consome tornaria o teste fragil a mudancas do SDK que nao nos afetam.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from engineering.copilot import agent


@dataclass
class _Bloco:
    type: str
    text: str = ""
    name: str = ""
    input: dict = field(default_factory=dict)
    id: str = "tu_1"


@dataclass
class _Mensagem:
    content: list[_Bloco]
    stop_reason: str = "end_turn"


class _Runner:
    """Imita o tool_runner: itera mensagens e devolve o tool_result de cada uma."""

    def __init__(self, turnos: list[tuple[_Mensagem, Any]]):
        self._turnos = turnos
        self._indice = -1

    def __iter__(self):
        for i, (mensagem, _) in enumerate(self._turnos):
            self._indice = i
            yield mensagem

    def generate_tool_call_response(self):
        _, resultado = self._turnos[self._indice]
        if resultado is None:
            return None
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "tu_1",
                    "content": [{"type": "text", "text": resultado}],
                }
            ],
        }


class _ClienteFalso:
    def __init__(self, turnos):
        self._turnos = turnos
        self.chamadas_recebidas: list[dict] = []
        cliente = self

        class _Messages:
            def tool_runner(self, **kwargs):
                cliente.chamadas_recebidas.append(kwargs)
                return _Runner(cliente._turnos)

        class _Beta:
            messages = _Messages()

        self.beta = _Beta()


def _turno_com_ferramenta(nome: str, argumentos: dict, resultado_json: str):
    return (_Mensagem([_Bloco(type="tool_use", name=nome, input=argumentos)]), resultado_json)


def _turno_final(texto: str):
    return (_Mensagem([_Bloco(type="text", text=texto)]), None)


class TestLoop:
    def test_junta_chamadas_e_resultados(self) -> None:
        cliente = _ClienteFalso(
            [
                _turno_com_ferramenta("consultar_ativo", {"asset_id": "EQ-001"}, '{"rul_previsto_ciclos": 12.5}'),
                _turno_final("O RUL previsto e de 12,5 ciclos."),
            ]
        )
        r = agent.responder("Como esta o EQ-001?", cliente=cliente)

        assert r.texto == "O RUL previsto e de 12,5 ciclos."
        assert r.chamadas == [{"ferramenta": "consultar_ativo", "argumentos": {"asset_id": "EQ-001"}}]
        assert r.iteracoes == 2

    def test_encadeia_varias_ferramentas(self) -> None:
        cliente = _ClienteFalso(
            [
                _turno_com_ferramenta("fila_de_manutencao", {"limite": 1}, '{"ativos": [{"asset_id": "EQ-004"}]}'),
                _turno_com_ferramenta("comparar_com_pares", {"asset_id": "EQ-004"}, '{"pares": 3}'),
                _turno_final("O EQ-004 lidera a fila e perde para os 3 pares."),
            ]
        )
        r = agent.responder("Qual o pior ativo e como ele se compara?", cliente=cliente)
        assert [c["ferramenta"] for c in r.chamadas] == ["fila_de_manutencao", "comparar_com_pares"]
        assert len(r.resultados) == 2

    def test_para_no_teto_de_iteracoes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Sem teto, um modelo em loop consumiria o orcamento inteiro em silencio."""
        monkeypatch.setattr(agent, "MAX_ITERACOES", 3)
        turnos = [_turno_com_ferramenta("resumo_da_frota", {}, '{"ativos_em_operacao": 248}')] * 10
        r = agent.responder("...", cliente=_ClienteFalso(turnos))
        assert r.iteracoes == 3

    def test_usa_o_modelo_e_o_pensamento_configurados(self) -> None:
        cliente = _ClienteFalso([_turno_final("ok")])
        agent.responder("oi", cliente=cliente)
        enviado = cliente.chamadas_recebidas[0]

        assert enviado["model"] == "claude-opus-5"
        # Adaptativo, sem budget_tokens: ele foi removido nos modelos atuais e
        # enviar o parametro devolveria 400.
        assert enviado["thinking"] == {"type": "adaptive"}
        assert "budget_tokens" not in enviado.get("thinking", {})

    def test_passa_o_historico_adiante(self) -> None:
        cliente = _ClienteFalso([_turno_final("ok")])
        historico = [{"role": "user", "content": "anterior"}, {"role": "assistant", "content": "resposta"}]
        agent.responder("nova", cliente=cliente, historico=historico)

        mensagens = cliente.chamadas_recebidas[0]["messages"]
        assert len(mensagens) == 3
        assert mensagens[-1] == {"role": "user", "content": "nova"}


class TestAterramentoNoLoop:
    def test_resposta_aterrada_e_marcada_confiavel(self) -> None:
        cliente = _ClienteFalso(
            [
                _turno_com_ferramenta("consultar_ativo", {"asset_id": "EQ-001"}, '{"rul_previsto_ciclos": 12.5}'),
                _turno_final("RUL de 12,5 ciclos."),
            ]
        )
        r = agent.responder("...", cliente=cliente)
        assert r.confiavel
        assert r.veredito.aterrado

    def test_numero_inventado_e_sinalizado(self) -> None:
        """O caso que justifica o subsistema inteiro."""
        cliente = _ClienteFalso(
            [
                _turno_com_ferramenta("consultar_ativo", {"asset_id": "EQ-001"}, '{"rul_previsto_ciclos": 12.5}'),
                _turno_final("RUL de 12,5 ciclos, com custo historico de R$ 777.777."),
            ]
        )
        r = agent.responder("...", cliente=cliente)

        assert not r.confiavel
        assert 777777.0 in [s.valor for s in r.veredito.suspeitos]

    def test_resposta_sem_ferramenta_nenhuma_e_toda_suspeita(self) -> None:
        """Modelo respondendo de memoria e o pior caso, e tem que aparecer."""
        cliente = _ClienteFalso([_turno_final("A frota tem 300 ativos e MTBF de 400 dias.")])
        r = agent.responder("...", cliente=cliente)

        assert not r.confiavel
        assert len(r.veredito.suspeitos) == 2


class TestRastro:
    def test_formata_as_chamadas_para_leitura(self) -> None:
        cliente = _ClienteFalso(
            [
                _turno_com_ferramenta("fila_de_manutencao", {"limite": 5, "plant_code": "BR02"}, "{}"),
                _turno_final("ok"),
            ]
        )
        rastro = agent.formatar_rastro(agent.responder("...", cliente=cliente))

        assert "fila_de_manutencao" in rastro
        assert "plant_code='BR02'" in rastro

    def test_sem_chamada_diz_isso(self) -> None:
        r = agent.responder("...", cliente=_ClienteFalso([_turno_final("ok")]))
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
