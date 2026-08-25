"""Testes da politica de promocao.

A regra decide o que vai para producao, e um erro aqui nao levanta excecao --
so coloca o modelo errado servindo, com o relatorio anunciando outro.

A politica tem DUAS travas, e os testes as mantem separadas de proposito:

- `FAMILIAS_SERVIVEIS` e uma restricao de ENGENHARIA (a inferencia sabe operar
  aquela familia?).
- `SERVING_SCORE_TOLERANCE` e uma decisao de QUALIDADE (a diferenca de score e
  material?).

Confundi-las seria o defeito: alargar a tolerancia para excluir uma familia
produz o mesmo resultado afirmando algo falso -- que os modelos sao
equivalentes.
"""

import pandas as pd
import pytest

from engineering.ml import promotion
from engineering.ml.promotion import (
    SCORE_COLUMN,
    SEQUENCE,
    SERVING_SCORE_TOLERANCE,
    TABULAR,
    promotion_rationale,
    select_serving_model,
)


def _summary(rows):
    """Tabela minima que a politica consome.

    A coluna e `SCORE_COLUMN` e nao um literal: se o criterio de promocao mudar
    de metrica outra vez, estes testes acompanham em vez de testar uma coluna
    que ninguem mais le.
    """
    return pd.DataFrame([{"model": m, "family": f, SCORE_COLUMN: s} for m, f, s in rows])


class TestRestricaoDeServibilidade:
    """A trava de engenharia: o que a inferencia consegue operar."""

    def test_familia_nao_servivel_nao_e_promovida_por_melhor_que_seja(self):
        """O caso real da execucao: LSTM 28% melhor no CV, e ainda assim fora.

        Nao e a tolerancia que o exclui -- 28% esta muito alem dela. E a
        restricao, e ela precisa ser o que decide.
        """
        summary = _summary([("lstm", SEQUENCE, 7.82), ("catboost", TABULAR, 10.02), ("gbt", TABULAR, 10.03)])
        assert select_serving_model(summary)["model"] == "catboost"

    def test_a_restricao_e_uma_chave_e_nao_um_hardcode(self, monkeypatch):
        """Servida a familia sequencial, a decisao muda sozinha.

        E o que separa "politica" de "preferencia disfarcada": se acrescentar a
        familia a lista nao mudasse nada, o codigo estaria mentindo sobre ter
        uma regra.
        """
        summary = _summary([("lstm", SEQUENCE, 7.82), ("catboost", TABULAR, 10.02)])
        assert select_serving_model(summary)["model"] == "catboost"

        monkeypatch.setattr(promotion, "FAMILIAS_SERVIVEIS", (TABULAR, SEQUENCE))
        assert select_serving_model(summary)["model"] == "lstm"

    def test_sem_nenhum_modelo_servivel_falha_alto(self):
        """Erro explicito, nao promocao silenciosa de algo que nao roda."""
        summary = _summary([("lstm", SEQUENCE, 7.82)])
        with pytest.raises(ValueError, match="Nenhum modelo servivel"):
            select_serving_model(summary)

    def test_a_restricao_e_aplicada_antes_da_tolerancia(self):
        """Ordem importa: filtrar depois deixaria a execucao sem candidato.

        Aqui o melhor absoluto e sequencial e os tabulares estao todos fora da
        tolerancia em relacao a ele. Se a tolerancia fosse aplicada primeiro,
        nenhum tabular sobraria e nao haveria quem promover.
        """
        summary = _summary([("lstm", SEQUENCE, 10.0), ("catboost", TABULAR, 100.0), ("gbt", TABULAR, 120.0)])
        assert select_serving_model(summary)["model"] == "catboost"


class TestToleranciaDeScore:
    """A trava de qualidade, aplicada DENTRO do que e servivel."""

    def test_empate_pratico_decide_pelo_score(self):
        """Dois tabulares empatados em custo: decide o score, nao a ordem da tabela."""
        summary = _summary([("gbt", TABULAR, 5614.0), ("catboost", TABULAR, 5600.0)])
        assert select_serving_model(summary)["model"] == "catboost"

    def test_fronteira_exata_da_tolerancia(self, monkeypatch):
        """Equivalencia pratica precisa ter um limite verificavel.

        Com as duas familias servidas, o caso volta a ser o do trade de custo:
        dentro da tolerancia ganha o mais barato de operar; fora, ganha o score.
        """
        monkeypatch.setattr(promotion, "FAMILIAS_SERVIVEIS", (TABULAR, SEQUENCE))
        melhor = 1000.0
        dentro = _summary([("lstm", SEQUENCE, melhor), ("gbt", TABULAR, melhor * (1 + SERVING_SCORE_TOLERANCE))])
        fora = _summary([("lstm", SEQUENCE, melhor), ("gbt", TABULAR, melhor * (1 + SERVING_SCORE_TOLERANCE) + 1)])

        assert select_serving_model(dentro)["model"] == "gbt"
        assert select_serving_model(fora)["model"] == "lstm"

    def test_score_perfeito_nao_colapsa_a_tolerancia(self):
        """Score 0 zera a margem multiplicativa; o melhor continua elegivel a si mesmo."""
        summary = _summary([("catboost", TABULAR, 0.0), ("gbt", TABULAR, 10.0)])
        assert select_serving_model(summary)["model"] == "catboost"

    def test_baseline_nunca_e_promovido(self):
        """O piso de comparacao esta longe demais para entrar na tolerancia."""
        summary = _summary([("gbt", TABULAR, 5614.0), ("lstm", SEQUENCE, 5554.0), ("baseline_mean", TABULAR, 189682.0)])
        assert select_serving_model(summary)["model"] == "gbt"


class TestRacionalParaORelatorio:
    """O relatorio le daqui; se o racional mentir, a documentacao mente junto."""

    def test_distingue_exclusao_por_restricao_de_troca_por_custo(self):
        """Sao dois motivos diferentes, e o leitor precisa saber qual foi."""
        summary = _summary([("lstm", SEQUENCE, 7.82), ("catboost", TABULAR, 10.02)])
        r = promotion_rationale(summary)

        assert r["excluded_by_constraint"]
        assert not r["traded_complexity"]
        assert r["promoted"]["model"] == "catboost"
        assert r["best_overall"]["model"] == "lstm"
        assert r["best_servable"]["model"] == "catboost"
        assert r["gap_to_best"] == pytest.approx((10.02 - 7.82) / 7.82)
        assert r["gap_to_best_servable"] == pytest.approx(0.0)

    def test_reporta_troca_por_custo_quando_e_esse_o_motivo(self, monkeypatch):
        monkeypatch.setattr(promotion, "FAMILIAS_SERVIVEIS", (TABULAR, SEQUENCE))
        summary = _summary([("lstm", SEQUENCE, 5554.0), ("gbt", TABULAR, 5614.0)])
        r = promotion_rationale(summary)

        assert r["traded_complexity"]
        assert not r["excluded_by_constraint"]
        assert r["promoted"]["model"] == "gbt"
        assert r["gap_to_best"] == pytest.approx((5614.0 - 5554.0) / 5554.0)

    def test_sem_dilema_nenhum(self):
        """O relatorio precisa saber a diferenca: sem isso explicaria um dilema inexistente."""
        r = promotion_rationale(_summary([("gbt", TABULAR, 5554.0), ("catboost", TABULAR, 6600.0)]))

        assert not r["traded_complexity"]
        assert not r["excluded_by_constraint"]
        assert r["gap_to_best"] == pytest.approx(0.0)

    def test_familias_serviveis_aparecem_no_racional(self):
        """O relatorio cita a lista; ela nao pode ficar so no codigo."""
        r = promotion_rationale(_summary([("gbt", TABULAR, 5554.0)]))
        assert r["servable_families"] == [TABULAR]
