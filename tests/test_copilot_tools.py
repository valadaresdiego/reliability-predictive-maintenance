"""Testes das ferramentas do copiloto, com a camada de dados substituida.

Duas propriedades importam mais do que os valores:

1. **Todo resultado tem que ser serializavel em JSON.** Ele vai para dentro de
   uma mensagem da API. Um `numpy.int64` ou um `Decimal` vazando de um mart
   quebra a chamada inteira -- e quebra tarde, depois do modelo ja ter decidido
   chamar a ferramenta.

2. **As razoes tem que sair de `kpi`, nao de media de coluna.** Se o copiloto
   respondesse "MTBF da BR02" com um numero diferente do painel, o projeto teria
   dois donos da mesma verdade.
"""

from __future__ import annotations

import json
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from engineering.copilot import tools
from engineering.dashboard import data, kpi

PLANTAS = ["BR01", "BR02"]


def _saude() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "asset_id": ["EQ-001", "EQ-002", "EQ-003", "EQ-004"],
            "equipment_type": ["gas_turbine", "gas_turbine", "injection_pump", "injection_pump"],
            "plant_code": ["BR01", "BR02", "BR01", "BR02"],
            "criticality": ["high", "medium", "low", "high"],
            "priority_rank": [1, 2, 3, 4],
            "priority_tier": ["P1", "P2", "P3", "P1"],
            "risk_band": ["critico", "alto", "baixo", "critico"],
            # numpy int64 de proposito: e o que o mart devolve de verdade.
            "predicted_rul": np.array([12.5, 44.0, 125.0, 8.25]),
            "anomaly_alarm": np.array([True, False, False, True]),
            "cycles_since_alarm": np.array([14, 0, 0, 3]),
            "total_cost": np.array([500000.0, 120000.0, 30000.0, 640000.0]),
            "rul_model_name": "cmapss_rul_regressor",
            "rul_model_version": "3",
        }
    )


def _confiabilidade() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "asset_id": ["EQ-001", "EQ-002", "EQ-003", "EQ-004"],
            "equipment_type": ["gas_turbine", "gas_turbine", "injection_pump", "injection_pump"],
            "plant_code": ["BR01", "BR02", "BR01", "BR02"],
            "criticality": ["high", "medium", "low", "high"],
            "total_uptime_days": np.array([1000.0, 500.0, 2000.0, 100.0]),
            "n_failures_total": np.array([4, 2, 1, 10]),
            "mtbf_days": np.array([250.0, 250.0, 2000.0, 10.0]),
            "n_repairs": np.array([4, 2, 1, 10]),
            "total_downtime_hours_corrective": np.array([40.0, 20.0, 5.0, 200.0]),
            "mttr_hours": np.array([10.0, 10.0, 5.0, 20.0]),
            "availability_pct": np.array([99.0, 99.5, 99.9, 91.0]),
            # Decimal de proposito: e o que o psycopg2 devolve para `numeric`.
            "total_cost": [Decimal("500000.00"), Decimal("120000.00"), Decimal("30000.00"), Decimal("640000.00")],
            "total_cost_corrective": np.array([400000.0, 60000.0, 5000.0, 600000.0]),
            "cost_per_downtime_hour": np.array([10000.0, 3000.0, 1000.0, 3000.0]),
            "total_production_lost": np.array([8000.0, 1000.0, 100.0, 12000.0]),
        }
    )


def _mensal() -> pd.DataFrame:
    linhas = []
    for ativo in ["EQ-001", "EQ-002"]:
        for m in range(8):
            linhas.append(
                {
                    "asset_id": ativo,
                    "plant_code": "BR01" if ativo == "EQ-001" else "BR02",
                    "criticality": "high",
                    "year_month": pd.Timestamp("2026-01-01") + pd.DateOffset(months=m),
                    "availability_pct": 99.0 - m * 0.1,
                    "downtime_hours": 5.0 + m,
                    "days_in_month": 30,
                    "total_cost_in_month": 10000.0 * (m + 1),
                    "n_failure_events_in_month": m % 2,
                    "lost_volume": 100.0 * m,
                }
            )
    return pd.DataFrame(linhas)


@pytest.fixture(autouse=True)
def _dados(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data, "saude_dos_ativos", _saude)
    monkeypatch.setattr(data, "confiabilidade_por_ativo", _confiabilidade)
    monkeypatch.setattr(data, "confiabilidade_mensal", _mensal)


def _serializavel(valor) -> bool:
    try:
        json.dumps(valor, ensure_ascii=False)
    except (TypeError, ValueError):
        return False
    return True


class TestSerializacao:
    """Um numpy/Decimal vazando quebra a chamada de API, nao um assert."""

    def test_toda_ferramenta_devolve_json_valido(self) -> None:
        resultados = [
            tools.consultar_ativo("EQ-001"),
            tools.consultar_ativo("NAO-EXISTE"),
            tools.fila_de_manutencao(limite=3),
            tools.resumo_da_frota(),
            tools.resumo_da_frota(plant_code="BR01"),
            tools.comparar_com_pares("EQ-001"),
            tools.historico_mensal("EQ-001", meses=4),
        ]
        for r in resultados:
            assert _serializavel(r), r

    def test_decimal_do_postgres_vira_float(self) -> None:
        custo = tools.consultar_ativo("EQ-001")["custo_total"]
        assert isinstance(custo, float)


class TestConsultarAtivo:
    def test_traz_risco_e_confiabilidade_juntos(self) -> None:
        r = tools.consultar_ativo("EQ-001")
        assert r["encontrado"]
        assert r["prioridade"] == "P1"
        assert r["alarme_de_anomalia"] is True
        assert r["mtbf_dias"] == 250.0

    def test_ativo_inexistente_explica_por_que(self) -> None:
        """Resposta vazia faria o modelo inventar; a explicacao evita isso."""
        r = tools.consultar_ativo("NAO-EXISTE")
        assert not r["encontrado"]
        assert "operacao" in r["motivo"]

    def test_avisa_que_o_rul_tem_teto(self) -> None:
        assert tools.consultar_ativo("EQ-003")["rul_tem_teto_em_125"] is True


class TestFila:
    def test_respeita_a_ordem_materializada(self) -> None:
        posicoes = [a["posicao"] for a in tools.fila_de_manutencao(limite=4)["ativos"]]
        assert posicoes == sorted(posicoes)

    def test_filtra_por_planta(self) -> None:
        r = tools.fila_de_manutencao(plant_code="BR01")
        assert {a["planta"] for a in r["ativos"]} == {"BR01"}
        assert r["total_no_recorte"] == 2

    def test_limite_tem_teto(self) -> None:
        """Sem teto, o modelo pediria a frota inteira e estouraria o contexto."""
        assert tools.fila_de_manutencao(limite=9999)["mostrando"] <= tools.LIMITE_FILA_MAXIMO

    def test_recorte_vazio_nao_quebra(self) -> None:
        r = tools.fila_de_manutencao(plant_code="BR99")
        assert r["total_no_recorte"] == 0
        assert r["ativos"] == []


class TestResumoDaFrota:
    def test_recalcula_as_razoes_das_somas_brutas(self) -> None:
        """O numero tem que bater com kpi, nao com a media da coluna."""
        conf = _confiabilidade()
        esperado = kpi.mtbf_days(conf["total_uptime_days"].sum(), conf["n_failures_total"].sum())
        assert tools.resumo_da_frota()["mtbf_dias"] == pytest.approx(esperado)

    def test_o_recalculo_difere_da_media_das_razoes(self) -> None:
        """Se os dois coincidissem, o teste acima nao provaria nada."""
        conf = _confiabilidade()
        media_ingenua = conf["mtbf_days"].mean()
        assert tools.resumo_da_frota()["mtbf_dias"] != pytest.approx(media_ingenua)

    def test_filtro_muda_o_agregado(self) -> None:
        assert tools.resumo_da_frota(plant_code="BR01")["mtbf_dias"] != tools.resumo_da_frota()["mtbf_dias"]

    def test_carrega_a_nota_sobre_as_razoes(self) -> None:
        """O modelo le a nota e nao tenta somar as razoes depois."""
        assert "somas brutas" in tools.resumo_da_frota()["nota_sobre_as_razoes"]


class TestCompararComPares:
    def test_compara_dentro_do_tipo_de_equipamento(self) -> None:
        r = tools.comparar_com_pares("EQ-001")
        assert r["tipo_equipamento"] == "gas_turbine"
        assert r["pares"] == 1

    def test_percentil_orienta_para_o_lado_certo(self) -> None:
        """MTBF: maior e melhor. Custo: menor e melhor. Confundir inverte a leitura."""
        r = tools.comparar_com_pares("EQ-004")  # pior bomba: MTBF 10 contra 2000
        assert r["mtbf_dias"]["percentil"] == pytest.approx(0.0)
        assert r["custo_total"]["percentil"] == pytest.approx(0.0)


class TestHistoricoMensal:
    def test_traz_os_meses_mais_recentes(self) -> None:
        meses = tools.historico_mensal("EQ-001", meses=3)["meses"]
        assert len(meses) == 3
        assert meses[-1]["mes"] > meses[0]["mes"]

    def test_teto_de_meses(self) -> None:
        assert len(tools.historico_mensal("EQ-001", meses=999)["meses"]) <= 24
