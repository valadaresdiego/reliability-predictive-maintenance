"""Amarra o vocabulario do painel ao SQL que realmente produz os valores.

Contexto do bug que originou estes testes: o painel assumiu que `risk_band`
vinha em ingles (`low`/`medium`/`high`/`critical`), mas a macro dbt
`asset_risk.sql` emite em portugues (`baixo`/`medio`/`alto`/`critico`). O
resultado nao era um erro -- era um mapa de calor com uma unica linha rotulada
`null` e a ordem das faixas embaralhada.

Nenhum teste de execucao pegaria isso: o codigo roda, o grafico e gerado, e o
numero da tela e que fica errado. Por isso a checagem le o SQL.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from engineering.dashboard import theme

MACRO_RISCO = Path(__file__).resolve().parents[1] / "dbt" / "reliability_dbt" / "macros" / "asset_risk.sql"
SEED_EQUIPAMENTOS = Path(__file__).resolve().parents[1] / "dbt" / "reliability_dbt" / "seeds" / "equipment_types.csv"


def _faixas_da_macro() -> set[str]:
    """Extrai os literais de faixa que a macro `rul_risk_band` pode devolver."""
    sql = MACRO_RISCO.read_text(encoding="utf-8")
    # So a primeira macro: a segunda (maintenance_priority_tier) devolve tiers.
    corpo = sql.split("{% macro maintenance_priority_tier")[0]
    return {
        valor
        for par in re.findall(r"then '(\w+)'|else '(\w+)'", corpo)
        for valor in par
        if valor
    }


def _tiers_da_macro() -> set[str]:
    sql = MACRO_RISCO.read_text(encoding="utf-8")
    return set(re.findall(r"'(P[1-4])'", sql))


def _criticidades_do_seed() -> set[str]:
    """Valores possiveis de criticidade, vindos do seed de tipos de equipamento.

    A coluna chama `criticality_default` -- e o padrao POR TIPO, que o cadastro
    do ativo carrega para `dim_asset.criticality`.
    """
    linhas = SEED_EQUIPAMENTOS.read_text(encoding="utf-8").strip().splitlines()
    cabecalho = linhas[0].split(",")
    indice = cabecalho.index("criticality_default")
    return {linha.split(",")[indice].strip() for linha in linhas[1:]}


class TestVocabulario:
    def test_faixas_de_risco_batem_com_a_macro(self) -> None:
        assert set(theme.ORDEM_FAIXA_RISCO) == _faixas_da_macro()

    def test_todo_rotulo_de_faixa_existe(self) -> None:
        assert set(theme.ROTULO_FAIXA_RISCO) == set(theme.ORDEM_FAIXA_RISCO)

    def test_toda_faixa_tem_cor(self) -> None:
        assert set(theme.CLARO.status_por_faixa) == set(theme.ORDEM_FAIXA_RISCO)
        assert set(theme.ESCURO.status_por_faixa) == set(theme.ORDEM_FAIXA_RISCO)

    def test_tiers_batem_com_a_macro(self) -> None:
        assert set(theme.ORDEM_TIER) == _tiers_da_macro()

    def test_criticidade_bate_com_o_seed(self) -> None:
        assert set(theme.ORDEM_CRITICIDADE) == _criticidades_do_seed()
        assert set(theme.ROTULO_CRITICIDADE) == set(theme.ORDEM_CRITICIDADE)

    def test_sem_previsao_nao_usa_cor_de_status(self) -> None:
        """Ausencia de previsao nao e nivel de risco -- nao pode virar verde."""
        for paleta in (theme.CLARO, theme.ESCURO):
            cor = paleta.status_por_faixa["sem_previsao"]
            assert cor not in set(paleta.status.values())


class TestPaletas:
    @pytest.mark.parametrize("paleta", [theme.CLARO, theme.ESCURO])
    def test_rampa_ordinal_tem_um_passo_por_criticidade(self, paleta: theme.Paleta) -> None:
        assert len(paleta.ordinal_criticidade) == len(theme.ORDEM_CRITICIDADE)

    @pytest.mark.parametrize("paleta", [theme.CLARO, theme.ESCURO])
    def test_cores_sao_hex_validos(self, paleta: theme.Paleta) -> None:
        cores = [
            *paleta.categorico,
            *paleta.ordinal_criticidade,
            *paleta.sequencial,
            *paleta.status.values(),
            paleta.superficie,
            paleta.tinta_primaria,
        ]
        for cor in cores:
            assert re.fullmatch(r"#[0-9a-f]{6}", cor), cor

    def test_temas_tem_superficies_diferentes(self) -> None:
        """Se as superficies coincidissem, o tema escuro nao seria um tema."""
        assert theme.CLARO.superficie != theme.ESCURO.superficie

    def test_status_e_o_mesmo_nos_dois_temas(self) -> None:
        """Status nao e tematizado: verde e verde, no claro e no escuro."""
        assert theme.CLARO.status == theme.ESCURO.status
