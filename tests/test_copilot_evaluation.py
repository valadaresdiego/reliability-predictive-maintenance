"""Testa a apuracao da avaliacao, sem rede e sem modelo.

A avaliacao mede o copiloto; estes testes medem a MEDIDA. Sem eles, um erro na
apuracao viraria uma porcentagem errada apresentada com a mesma confianca de
uma certa -- que e, ironicamente, o modo de falha que a avaliacao existe para
detectar no modelo.

O foco esta em `valor_perto_do_rotulo`, a metrica nova: e ela que enxerga o
buraco que a verificacao de aterramento nao cobre -- numero certo, rotulo
errado. As outras duas metricas ja tinham cobertura em outros arquivos.
"""

from __future__ import annotations

import pytest

from engineering.copilot import agent, grounding
from engineering.copilot.evaluation import (
    Atribuicao,
    Fato,
    Pergunta,
    Placar,
    Resultado,
    avaliar_resposta,
    valor_perto_do_rotulo,
)
from engineering.copilot.perguntas import PERGUNTAS

MTBF = ("MTBF", "tempo medio entre falhas")


class TestAtribuicao:
    """O caso que justifica a avaliacao inteira: numero certo, rotulo errado."""

    def test_valor_certo_junto_do_rotulo(self) -> None:
        assert valor_perto_do_rotulo("O MTBF e de 258,7 dias.", MTBF, 258.7) is Atribuicao.CERTO

    def test_valor_trocado_e_pego(self) -> None:
        """Escrever o MTTR onde deveria estar o MTBF passa no aterramento."""
        texto = "MTBF: 35,4 horas | MTTR: 258,7 dias"
        assert valor_perto_do_rotulo(texto, MTBF, 258.7) is Atribuicao.TROCADO

    def test_rotulo_ausente_nao_conta_como_erro(self) -> None:
        """"Nao consegui verificar" e diferente de "o modelo errou"."""
        assert valor_perto_do_rotulo("A frota vai bem.", MTBF, 258.7) is Atribuicao.AUSENTE

    def test_aceita_o_nome_por_extenso(self) -> None:
        texto = "O tempo medio entre falhas e de 258,7 dias."
        assert valor_perto_do_rotulo(texto, MTBF, 258.7) is Atribuicao.CERTO

    def test_acento_nao_atrapalha(self) -> None:
        """O modelo alterna entre "medio" e "médio" sem avisar."""
        rotulos = ("tempo medio entre falhas", "tempo médio entre falhas")
        assert valor_perto_do_rotulo("O tempo médio entre falhas é 258,7 dias.", rotulos, 258.7) is Atribuicao.CERTO

    def test_arredondamento_conta_como_certo(self) -> None:
        """Mesma nocao de equivalencia do aterramento -- de proposito."""
        assert valor_perto_do_rotulo("MTBF de 258,7 dias.", MTBF, 258.7412) is Atribuicao.CERTO

    def test_so_o_primeiro_numero_depois_do_rotulo_conta(self) -> None:
        """Aceitar qualquer um da janela deixaria a troca passar."""
        texto = "MTBF: 35,4 h (o MTTR e 258,7)"
        assert valor_perto_do_rotulo(texto, MTBF, 258.7) is Atribuicao.TROCADO

    def test_numero_longe_do_rotulo_nao_e_creditado(self) -> None:
        longe = "MTBF" + " palavra" * 20 + " 258,7"
        assert valor_perto_do_rotulo(longe, MTBF, 258.7) is Atribuicao.TROCADO

    def test_contagem_vem_antes_do_substantivo(self) -> None:
        """Regressao: em portugues a contagem PRECEDE o substantivo.

        A primeira versao so olhava depois do rotulo, e marcou TROCADO todo
        fato de contagem dos dois modelos -- 56% e 35% de "erro" que era
        defeito da medida, nao das respostas. So foi percebido porque o padrao
        era identico nos dois, o que nao seria coincidencia.
        """
        texto = "A planta BR02 tem 62 ativos em operacao."
        assert valor_perto_do_rotulo(texto, ("ativos em operacao", "ativos"), 62) is Atribuicao.CERTO

    def test_contagem_antes_com_numero_espurio_depois(self) -> None:
        """"12 ativos em prioridade P1" -- o 1 do P1 nao pode ganhar do 12."""
        texto = "Existem 12 ativos em prioridade P1."
        assert valor_perto_do_rotulo(texto, ("ativos",), 12) is Atribuicao.CERTO

    def test_contagem_antes_errada_e_pega(self) -> None:
        """A correcao nao pode passar a aprovar contagem errada."""
        texto = "A planta BR02 tem 99 ativos em operacao."
        assert valor_perto_do_rotulo(texto, ("ativos em operacao", "ativos"), 62) is Atribuicao.TROCADO

    def test_identificador_nao_vence_o_valor(self) -> None:
        """Regressao: "EQ-TST-0173" a 10 chars do rotulo vencia o 4,61 a 48."""
        texto = "O ativo no topo e **EQ-TST-0173**. O RUL previsto para ele e **4,61 ciclos**."
        assert valor_perto_do_rotulo(texto, ("RUL",), 4.61) is Atribuicao.CERTO

    def test_ano_nao_vence_o_valor(self) -> None:
        """Regressao: "(outubro 2024) foi 100 %" -- data nao e medida."""
        texto = "A disponibilidade do ativo no mes mais recente (outubro 2024) foi **100 %**."
        assert valor_perto_do_rotulo(texto, ("disponibilidade",), 100.0) is Atribuicao.CERTO

    def test_numero_cortado_pela_janela_nao_conta(self) -> None:
        """Numero truncado nao e numero: foi assim que "2024" virou "20"."""
        texto = "MTBF" + " x" * 44 + "2024"
        assert valor_perto_do_rotulo(texto, ("MTBF",), 2024) is Atribuicao.TROCADO

    def test_rotulo_explicito_ganha_no_empate(self) -> None:
        """"1.000. MTBF: 258,7" -- o valor rotulado vence o numero anterior."""
        texto = "Custo 1.000. MTBF: 258,7 dias."
        assert valor_perto_do_rotulo(texto, MTBF, 258.7) is Atribuicao.CERTO

    def test_usa_a_mesma_equivalencia_do_aterramento(self) -> None:
        """Se divergissem, "o valor esta certo" dependeria de qual rodou."""
        escrito, valor = "368 000,70", 368000.70
        assert grounding.corresponde(valor, escrito, "", {368000.705})
        assert valor_perto_do_rotulo("Custo total 368 000,70.", ("custo total",), 368000.705) is Atribuicao.CERTO


class TestApuracao:
    def _resposta(self, texto: str, ferramentas: list[str], resultados: list) -> agent.Resposta:
        r = agent.Resposta(
            texto=texto,
            chamadas=[agent.Chamada(f, {}) for f in ferramentas],
            resultados=resultados,
        )
        r.veredito = grounding.verificar(texto, resultados)
        return r

    def _pergunta(self, esperadas: set[str]) -> Pergunta:
        return Pergunta("p", "?", frozenset(esperadas), list)

    def test_ferramenta_a_mais_nao_e_erro(self) -> None:
        """Chamar uma consulta extra para conferir e prudencia, nao defeito."""
        resposta = self._resposta("ok", ["resumo_da_frota", "fila_de_manutencao"], [])
        r = avaliar_resposta(self._pergunta({"resumo_da_frota"}), resposta, [])
        assert r.ferramentas_ok

    def test_ferramenta_faltando_e_erro(self) -> None:
        resposta = self._resposta("ok", ["fila_de_manutencao"], [])
        r = avaliar_resposta(self._pergunta({"resumo_da_frota"}), resposta, [])
        assert not r.ferramentas_ok

    def test_ferramenta_que_falhou_nao_conta(self) -> None:
        """Chamar e receber erro nao e ter consultado."""
        resposta = agent.Resposta(texto="ok", chamadas=[agent.Chamada("resumo_da_frota", {}, erro="caiu")])
        resposta.veredito = grounding.verificar("ok", [])
        r = avaliar_resposta(self._pergunta({"resumo_da_frota"}), resposta, [])
        assert not r.ferramentas_ok

    def test_agrega_aterramento_e_atribuicao(self) -> None:
        resposta = self._resposta("O MTBF e de 258,7 dias.", ["resumo_da_frota"], [{"mtbf": 258.7}])
        r = avaliar_resposta(self._pergunta({"resumo_da_frota"}), resposta, [Fato("mtbf", 258.7, MTBF)])

        assert r.aterrado
        assert r.atribuicoes == {"mtbf": Atribuicao.CERTO}
        assert (r.fatos_certos, r.fatos_trocados) == (1, 0)

    def test_aterrado_e_trocado_ao_mesmo_tempo(self) -> None:
        """O caso que separa as duas metricas.

        Os dois numeros vieram de ferramenta, entao o aterramento aprova. Mas o
        MTBF esta rotulado com o valor do MTTR -- e so a atribuicao ve isso.
        """
        texto = "MTBF: 35,4 horas. MTTR: 258,7 dias."
        resposta = self._resposta(texto, ["resumo_da_frota"], [{"mtbf": 258.7, "mttr": 35.4}])
        r = avaliar_resposta(self._pergunta({"resumo_da_frota"}), resposta, [Fato("mtbf", 258.7, MTBF)])

        assert r.aterrado, "o aterramento nao enxerga troca -- e por isso que a atribuicao existe"
        assert r.fatos_trocados == 1


class TestPlacar:
    def _r(self, **kwargs) -> Resultado:
        return Resultado(pergunta_id="p", **kwargs)

    def test_percentuais(self) -> None:
        placar = Placar("ollama", "m")
        placar.resultados = [
            self._r(ferramentas_ok=True, aterrado=True, atribuicoes={"a": Atribuicao.CERTO}),
            self._r(ferramentas_ok=True, aterrado=False, atribuicoes={"a": Atribuicao.TROCADO}),
            self._r(ferramentas_ok=False, aterrado=True, atribuicoes={"a": Atribuicao.AUSENTE}),
        ]
        assert placar.pct_ferramenta_certa == pytest.approx(66.7, abs=0.1)
        assert placar.pct_aterrado == pytest.approx(66.7, abs=0.1)
        assert placar.pct_atribuicao_certa == pytest.approx(33.3, abs=0.1)
        assert placar.pct_atribuicao_trocada == pytest.approx(33.3, abs=0.1)

    def test_pergunta_que_falhou_sai_das_medias(self) -> None:
        """Uma pergunta que estourou nao pode contar como acerto nem como erro."""
        placar = Placar("groq", "m")
        placar.resultados = [self._r(ferramentas_ok=True, aterrado=True), self._r(erro="timeout")]

        assert placar.falhas == 1
        assert len(placar.respondidas) == 1
        assert placar.pct_aterrado == 100.0

    def test_placar_vazio_nao_divide_por_zero(self) -> None:
        vazio = Placar("ollama", "m")
        assert (vazio.pct_aterrado, vazio.pct_atribuicao_certa, vazio.segundos_medios) == (0.0, 0.0, 0.0)


class TestConjuntoDePerguntas:
    def test_ids_unicos(self) -> None:
        ids = [p.id for p in PERGUNTAS]
        assert len(ids) == len(set(ids))

    def test_cobre_as_cinco_ferramentas(self) -> None:
        """Uma ferramenta sem pergunta e uma ferramenta sem medida."""
        from engineering.copilot.tools import FERRAMENTAS

        exercitadas = {f for p in PERGUNTAS for f in p.ferramentas_esperadas}
        assert {f.__name__ for f in FERRAMENTAS} == exercitadas

    def test_tem_perguntas_negativas(self) -> None:
        """Sem elas, a avaliacao premiaria quem inventa em vez de dizer "nao sei"."""
        sem_ferramenta_ou_sem_fato = [p for p in PERGUNTAS if not p.ferramentas_esperadas]
        assert sem_ferramenta_ou_sem_fato, "falta a pergunta fora de escopo"

    def test_toda_pergunta_tem_texto_e_fatos_chamaveis(self) -> None:
        for p in PERGUNTAS:
            assert p.texto.strip() and callable(p.fatos), p.id
