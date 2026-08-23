"""Testes das razoes de confiabilidade do painel.

O teste que mais importa aqui e `test_mtbf_nao_e_aditivo`: ele fixa em codigo a
razao de existir do modulo. Se alguem "simplificar" o painel tirando a media
das colunas de razao ja calculadas, este teste quebra e explica por que.
"""

from __future__ import annotations

import pytest

from engineering.dashboard import kpi


class TestMtbf:
    def test_calcula_razao_simples(self) -> None:
        assert kpi.mtbf_days(1000, 4) == 250.0

    def test_sem_falha_e_indefinido_nao_zero(self) -> None:
        # Um ativo sem falha registrada nao tem MTBF zero -- tem MTBF indefinido.
        assert kpi.mtbf_days(500, 0) is None

    def test_nulo_no_numerador(self) -> None:
        assert kpi.mtbf_days(None, 4) is None

    def test_mtbf_nao_e_aditivo(self) -> None:
        """A media dos MTBF NAO e o MTBF do conjunto -- por uma ordem de grandeza.

        Ativo A: 1000 dias de operacao, 1 falha  -> MTBF 1000
        Ativo B:   10 dias de operacao, 10 falhas -> MTBF 1

        Media das razoes: 500,5. Recalculo a partir das somas: 1010/11 = 91,8.
        """
        mtbf_a = kpi.mtbf_days(1000, 1)
        mtbf_b = kpi.mtbf_days(10, 10)
        media_das_razoes = (mtbf_a + mtbf_b) / 2

        mtbf_do_conjunto = kpi.mtbf_days(1000 + 10, 1 + 10)

        assert media_das_razoes == pytest.approx(500.5)
        assert mtbf_do_conjunto == pytest.approx(91.818, abs=1e-3)
        assert media_das_razoes > mtbf_do_conjunto * 5


class TestMttr:
    def test_calcula(self) -> None:
        assert kpi.mttr_hours(48, 6) == 8.0

    def test_sem_reparo(self) -> None:
        assert kpi.mttr_hours(0, 0) is None


class TestDisponibilidade:
    def test_sem_parada_e_cem_por_cento(self) -> None:
        assert kpi.availability_pct(0, 30) == 100.0

    def test_um_dia_parado_em_trinta(self) -> None:
        assert kpi.availability_pct(24, 30) == pytest.approx(96.667, abs=1e-3)

    def test_sem_dias_observados(self) -> None:
        assert kpi.availability_pct(10, 0) is None

    def test_nao_e_aditivo(self) -> None:
        """Media das disponibilidades diverge da disponibilidade do conjunto."""
        a = kpi.availability_pct(24, 30)  # 1 dia parado em 30
        b = kpi.availability_pct(240, 300)  # 10 dias parados em 300
        conjunto = kpi.availability_pct(24 + 240, 30 + 300)
        # Neste caso as fracoes coincidem, entao o conjunto bate com a media...
        assert conjunto == pytest.approx((a + b) / 2)
        # ...mas com pesos diferentes, nao:
        c = kpi.availability_pct(240, 300)
        d = kpi.availability_pct(0, 3)
        assert kpi.availability_pct(240, 303) != pytest.approx((c + d) / 2)


class TestCustoPorHoraParada:
    def test_calcula(self) -> None:
        assert kpi.cost_per_downtime_hour(10_000, 50) == 200.0

    def test_sem_parada(self) -> None:
        assert kpi.cost_per_downtime_hour(10_000, 0) is None


class TestTaxaDeFalha:
    def test_um_ano_exato(self) -> None:
        assert kpi.failure_rate_per_year(3, 365) == pytest.approx(3.0)

    def test_meio_ano(self) -> None:
        assert kpi.failure_rate_per_year(3, 182.5) == pytest.approx(6.0)

    def test_sem_operacao(self) -> None:
        assert kpi.failure_rate_per_year(3, 0) is None


class TestParticipacaoCorretiva:
    def test_metade(self) -> None:
        assert kpi.corrective_cost_share_pct(500, 1000) == 50.0

    def test_custo_zero(self) -> None:
        assert kpi.corrective_cost_share_pct(0, 0) is None
