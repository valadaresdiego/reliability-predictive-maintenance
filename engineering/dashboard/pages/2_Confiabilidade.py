"""Pagina 2: Confiabilidade -- MTBF, MTTR, disponibilidade e a serie mensal.

O ponto delicado desta pagina inteira: **toda razao e recalculada a partir das
somas brutas no recorte que o usuario escolheu**. Nenhuma media de razao.
Ver `engineering/dashboard/kpi.py` para o exemplo numerico do erro que isso
evita.
"""

from __future__ import annotations

import sys
from pathlib import Path

# `streamlit run` coloca a pasta do SCRIPT no sys.path, nao a raiz do
# repositorio -- diferente do pytest e do `uvicorn` rodado da raiz. Sem isto,
# `import engineering` falha ao abrir o painel, mesmo com tudo instalado.
# Procurar o pyproject.toml subindo a arvore funciona igual para app.py e para
# as paginas, que estao em niveis diferentes.
_RAIZ = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from engineering.dashboard import charts, data, kpi  # noqa: E402
from engineering.dashboard.theme import ROTULO_CRITICIDADE, paleta_ativa  # noqa: E402
from engineering.dashboard.ui import (  # noqa: E402
    aviso_sem_dados,
    barra_de_filtros,
    configurar_pagina,
    formatar_numero,
    linha_de_indicadores,
    vista_de_tabela,
)

configurar_pagina("Confiabilidade")


def _mtbf_por_planta(ativos: pd.DataFrame) -> pd.DataFrame:
    """MTBF do CONJUNTO de cada planta, nao a media dos MTBF dos ativos."""
    somas = ativos.groupby("plant_code", dropna=False)[["total_uptime_days", "n_failures_total"]].sum()
    somas["mtbf_days"] = [
        kpi.mtbf_days(linha.total_uptime_days, linha.n_failures_total) for linha in somas.itertuples()
    ]
    return somas.reset_index().dropna(subset=["mtbf_days"])


def _serie_mensal(mensal: pd.DataFrame) -> pd.DataFrame:
    agregado = mensal.groupby("year_month", dropna=False).agg(
        downtime_hours=("downtime_hours", "sum"),
        days_in_month=("days_in_month", "sum"),
        total_cost_in_month=("total_cost_in_month", "sum"),
        lost_volume=("lost_volume", "sum"),
    )
    agregado["availability_pct"] = [
        kpi.availability_pct(linha.downtime_hours, linha.days_in_month) for linha in agregado.itertuples()
    ]
    agregado = agregado.reset_index()
    agregado["year_month"] = pd.to_datetime(agregado["year_month"].astype(str))
    return agregado.sort_values("year_month")


def main() -> None:
    paleta = paleta_ativa()
    filtros = barra_de_filtros(data.opcoes_de_filtro())

    ativos = data.aplicar_filtros(data.confiabilidade_por_ativo(), **filtros)
    if ativos.empty:
        aviso_sem_dados()
        return

    st.title("Confiabilidade")
    st.caption(
        "Todas as razoes sao recalculadas a partir das somas brutas do recorte "
        "atual. Media de MTBF entre ativos daria outro numero -- e errado."
    )

    somas = ativos[
        [
            "total_uptime_days",
            "n_failures_total",
            "total_downtime_hours_corrective",
            "n_repairs",
            "total_cost_corrective",
        ]
    ].sum()

    # Sem juncao com o cadastro: `mart_reliability_monthly` ja traz plant_code,
    # equipment_type e criticality. Juntar de novo criaria plant_code_x/_y, e o
    # filtro deixaria de encontrar a coluna -- sem erro, so com numero errado.
    mensal_filtrado = data.aplicar_filtros(data.confiabilidade_mensal(), **filtros)
    serie = _serie_mensal(mensal_filtrado) if not mensal_filtrado.empty else pd.DataFrame()

    disponibilidade_global = kpi.availability_pct(
        mensal_filtrado["downtime_hours"].sum() if not mensal_filtrado.empty else None,
        mensal_filtrado["days_in_month"].sum() if not mensal_filtrado.empty else None,
    )

    linha_de_indicadores(
        [
            (
                "MTBF",
                formatar_numero(kpi.mtbf_days(somas.total_uptime_days, somas.n_failures_total), 1, " d"),
                f"{int(somas.n_failures_total):,} falhas".replace(",", "."),
            ),
            (
                "MTTR",
                formatar_numero(kpi.mttr_hours(somas.total_downtime_hours_corrective, somas.n_repairs), 1, " h"),
                f"{int(somas.n_repairs):,} reparos".replace(",", "."),
            ),
            ("Disponibilidade", formatar_numero(disponibilidade_global, 2, "%"), "do tempo de calendario"),
            (
                "Taxa de falha",
                formatar_numero(kpi.failure_rate_per_year(somas.n_failures_total, somas.total_uptime_days), 2, "/ano"),
                "por ativo, por ano",
            ),
        ]
    )

    st.divider()
    st.subheader("Ao longo do tempo")
    st.caption(
        "Disponibilidade e custo aparecem em graficos SEPARADOS. Empilhar os "
        "dois num grafico de dois eixos faria o alinhamento entre escalas "
        "sugerir uma correlacao que o dado nao afirma."
    )
    if serie.empty:
        st.info("Sem serie mensal para este recorte.")
    else:
        esq, dir_ = st.columns(2, gap="large")
        with esq:
            st.altair_chart(
                charts.serie_mensal(serie, "availability_pct", "Disponibilidade (%)", ",.2f", paleta),
                width="stretch",
                theme=None,
            )
        with dir_:
            st.altair_chart(
                charts.serie_mensal(serie, "total_cost_in_month", "Custo mensal (R$)", ",.0f", paleta),
                width="stretch",
                theme=None,
            )

    st.divider()
    esq, dir_ = st.columns([2, 3], gap="large")
    with esq:
        st.subheader("MTBF por planta")
        por_planta = _mtbf_por_planta(ativos)
        st.altair_chart(
            charts.barras_por_categoria(por_planta, "plant_code", "mtbf_days", "Planta", "MTBF (dias)", ",.0f", paleta),
            width="stretch",
            theme=None,
        )
    with dir_:
        st.subheader("Confiabilidade contra custo")
        dispersao = ativos.dropna(subset=["mtbf_days", "cost_per_downtime_hour"]).copy()
        dispersao["rotulo_criticidade"] = (
            dispersao["criticality"].map(ROTULO_CRITICIDADE).fillna(dispersao["criticality"])
        )
        if dispersao.empty:
            st.info("Nenhum ativo do recorte tem MTBF e custo por hora definidos.")
        else:
            st.altair_chart(
                charts.dispersao_confiabilidade_custo(dispersao, paleta),
                width="stretch",
                theme=None,
            )
            st.caption(
                "Canto inferior direito e o ativo saudavel: falha pouco e custa "
                "pouco quando para. Superior esquerdo drena dinheiro."
            )

    tabelas = {"MTBF por planta": por_planta}
    if not serie.empty:
        tabelas["Serie mensal"] = serie[["year_month", "availability_pct", "total_cost_in_month", "lost_volume"]]
    vista_de_tabela(tabelas)

    with st.expander("Por que `--` e diferente de zero"):
        st.markdown(
            """
Um ativo sem falha registrada nao tem MTBF **igual a zero** -- tem MTBF
**indefinido**. As funcoes de KPI devolvem nulo quando o denominador e zero, e
o painel mostra `--`.

A distincao importa porque zero contamina qualquer media adiante: um punhado de
ativos novos, sem historico, puxaria o MTBF do conjunto para baixo e faria a
planta parecer pior do que e.
"""
        )


main()
