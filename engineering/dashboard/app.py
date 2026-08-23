"""Painel de manutencao preditiva -- pagina 1: Fila de Manutencao.

Executar:
    streamlit run engineering/dashboard/app.py

A pagina responde uma pergunta so, que e a pergunta do negocio: **em qual ativo
mexer primeiro?** Tudo aqui serve a ela; o que nao serve foi para as outras
paginas.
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

from engineering.dashboard import charts, data  # noqa: E402
from engineering.dashboard.theme import (  # noqa: E402
    ORDEM_CRITICIDADE,
    ORDEM_FAIXA_RISCO,
    ORDEM_TIER,
    ROTULO_CRITICIDADE,
    ROTULO_FAIXA_RISCO,
    paleta_ativa,
)
from engineering.dashboard.ui import (  # noqa: E402
    aviso_sem_dados,
    barra_de_filtros,
    configurar_pagina,
    formatar_dinheiro,
    formatar_inteiro,
    linha_de_indicadores,
    vista_de_tabela,
)

configurar_pagina("Fila de Manutencao")


def _fila_formatada(frota: pd.DataFrame) -> pd.DataFrame:
    colunas = [
        "priority_rank",
        "asset_id",
        "plant_code",
        "criticality",
        "predicted_rul",
        "risk_band",
        "anomaly_alarm",
        "cycles_since_alarm",
        "total_cost",
    ]
    presentes = [c for c in colunas if c in frota.columns]
    fila = frota[presentes].sort_values("priority_rank")
    return fila.rename(
        columns={
            "priority_rank": "#",
            "asset_id": "Ativo",
            "plant_code": "Planta",
            "criticality": "Criticidade",
            "predicted_rul": "RUL previsto",
            "risk_band": "Risco",
            "anomaly_alarm": "Alarme",
            "cycles_since_alarm": "Ciclos em alarme",
            "total_cost": "Custo total",
        }
    )


def main() -> None:
    paleta = paleta_ativa()

    st.title("Fila de Manutencao")
    st.caption(
        "Ordem materializada no dbt (`priority_rank`), para que painel, API e "
        "qualquer outro consumidor leiam exatamente a mesma fila."
    )

    filtros = barra_de_filtros(data.opcoes_de_filtro())
    frota = data.aplicar_filtros(data.frota(), **filtros)

    if frota.empty:
        aviso_sem_dados()
        return

    em_alarme = int(frota["anomaly_alarm"].fillna(False).astype(bool).sum())
    p1 = frota[frota["priority_tier"] == "P1"]
    linha_de_indicadores(
        [
            ("Ativos em operacao", formatar_inteiro(len(frota)), None),
            ("Ativos em P1", formatar_inteiro(len(p1)), "prioridade maxima"),
            (
                "Frota em alarme",
                f"{100.0 * em_alarme / len(frota):.1f}%",
                f"{em_alarme} ativos",
            ),
            ("Custo dos P1", formatar_dinheiro(p1["total_cost"].sum()), "historico acumulado"),
        ]
    )

    st.divider()
    esquerda, direita = st.columns([3, 2], gap="large")

    with esquerda:
        st.subheader("A fila")
        fila = _fila_formatada(frota)
        st.dataframe(
            fila,
            hide_index=True,
            width="stretch",
            height=420,
            column_config={
                "RUL previsto": st.column_config.NumberColumn(
                    format="%.1f",
                    help="Ciclos restantes previstos. Teto de 125 (ADR 0006): acima disso o "
                    "modelo nao distingue, entao 125 significa 'muita folga'.",
                ),
                "Custo total": st.column_config.NumberColumn(format="R$ %.0f"),
                "Alarme": st.column_config.CheckboxColumn(help="Anomalia detectada e persistente"),
            },
        )

    with direita:
        st.subheader("Matriz de risco")
        st.caption(
            "Probabilidade (faixa de risco prevista) contra consequencia (criticidade "
            "cadastral). E a regra de priorizacao mostrada, nao um indice composto "
            "que esconde como o numero foi feito."
        )
        matriz = frota.groupby(["risk_band", "criticality"], dropna=False).size().reset_index(name="n_ativos")
        matriz["rotulo_risco"] = matriz["risk_band"].map(ROTULO_FAIXA_RISCO).fillna(matriz["risk_band"])
        matriz["rotulo_criticidade"] = matriz["criticality"].map(ROTULO_CRITICIDADE).fillna(matriz["criticality"])
        st.altair_chart(charts.matriz_de_risco(matriz, paleta), width="stretch", theme=None)

    st.divider()
    st.subheader("Onde a frota esta parada")
    esq, dir_ = st.columns(2, gap="large")
    with esq:
        por_faixa = (
            frota["risk_band"].map(ROTULO_FAIXA_RISCO).value_counts().rename_axis("faixa").reset_index(name="n_ativos")
        )
        st.altair_chart(
            charts.barras_por_categoria(
                por_faixa,
                "faixa",
                "n_ativos",
                "Faixa de risco",
                "Ativos",
                ",d",
                paleta,
                horizontal=True,
                altura=220,
            ),
            width="stretch",
            theme=None,
        )
    with dir_:
        por_tier = frota["priority_tier"].value_counts().rename_axis("tier").reset_index(name="n_ativos")
        st.altair_chart(
            charts.barras_por_categoria(
                por_tier,
                "tier",
                "n_ativos",
                "Prioridade",
                "Ativos",
                ",d",
                paleta,
                horizontal=True,
                altura=220,
            ),
            width="stretch",
            theme=None,
        )

    vista_de_tabela(
        {
            "Fila completa": fila,
            "Matriz de risco": matriz[["rotulo_risco", "rotulo_criticidade", "n_ativos"]],
        }
    )

    with st.expander("Como esta fila e montada"):
        st.markdown(
            f"""
A ordem **nao** e calculada aqui. Vem materializada de `mart_asset_health`, e o
painel so a exibe -- que e o que faz a fila do painel bater com a da API.

A regra, na macro dbt `asset_risk.sql`:

1. `predicted_rul` cai numa **faixa de risco** ({", ".join(ROTULO_FAIXA_RISCO[f] for f in ORDEM_FAIXA_RISCO)}).
2. Alarme de anomalia ativo **escala a faixa em um nivel**. Sao dois sinais
   independentes: o RUL vem do modelo de regressao, o alarme vem do detector de
   anomalia. Concordancia entre eles e evidencia; discordancia e motivo para
   olhar.
3. Faixa x **criticidade** ({", ".join(ROTULO_CRITICIDADE[c] for c in ORDEM_CRITICIDADE)}) cai numa matriz 4x3
   que produz o tier ({", ".join(ORDEM_TIER)}).

Uma matriz em vez de um indice ponderado de propósito: com pesos, ninguem
consegue dizer por que um ativo ficou em P2, e discutir a prioridade vira
discutir o peso. Com matriz, a resposta e uma celula.
"""
        )


main()
