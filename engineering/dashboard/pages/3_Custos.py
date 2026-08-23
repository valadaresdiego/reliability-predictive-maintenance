"""Pagina 3: Custos -- para onde o dinheiro de manutencao esta indo.

Aqui a composicao por elemento de custo e um grafico honesto, e vale dizer por
que: `mart_maintenance_cost_breakdown` tem grao `asset_id x cost_element`, ou
seja, o tipo de custo e um CAMPO categorico de verdade. No Power BI a mesma
composicao so existia como tres colunas separadas do mart de confiabilidade,
que nao da para colocar numa legenda.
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
from engineering.dashboard.theme import ROTULO_TIPO_ORDEM, paleta_ativa  # noqa: E402
from engineering.dashboard.ui import (  # noqa: E402
    aviso_sem_dados,
    barra_de_filtros,
    configurar_pagina,
    formatar_dinheiro,
    formatar_inteiro,
    formatar_numero,
    linha_de_indicadores,
    vista_de_tabela,
)

configurar_pagina("Custos")

TOPO_OFENSORES = 15
ROTULO_CATEGORIA = {
    "labor": "Mao de obra propria",
    "contractor": "Mao de obra contratada",
    "material": "Material",
    "services": "Servicos de terceiros",
}


def _empilhado_por_planta(ativos: pd.DataFrame) -> pd.DataFrame:
    """Converte as tres colunas de custo em forma longa, para virar serie."""
    colunas = {
        "total_cost_preventive": "preventive",
        "total_cost_predictive": "predictive",
        "total_cost_corrective": "corrective",
    }
    somas = ativos.groupby("plant_code", dropna=False)[list(colunas)].sum().reset_index()
    longo = somas.melt(id_vars="plant_code", var_name="coluna", value_name="valor")
    longo["tipo"] = longo["coluna"].map(lambda c: ROTULO_TIPO_ORDEM[colunas[c]])
    # A ordem da pilha e fixa e independe do valor: cor segue a entidade, e
    # filtrar uma planta nao pode reordenar nem repintar as series.
    ordem = {"Preventiva": 0, "Preditiva": 1, "Corretiva": 2}
    longo["ordem"] = longo["tipo"].map(ordem)
    return longo.sort_values(["plant_code", "ordem"])


def main() -> None:
    paleta = paleta_ativa()
    filtros = barra_de_filtros(data.opcoes_de_filtro())

    ativos = data.aplicar_filtros(data.confiabilidade_por_ativo(), **filtros)
    if ativos.empty:
        aviso_sem_dados()
        return

    st.title("Custos")
    st.caption(
        "Custo de manutencao por tipo de ordem, por elemento contabil e por "
        "ativo. A pergunta de fundo e se a operacao esta pagando para prevenir "
        "ou para remediar."
    )

    custo_total = float(ativos["total_cost"].sum())
    custo_corretivo = float(ativos["total_cost_corrective"].sum())
    linha_de_indicadores(
        [
            ("Custo total", formatar_dinheiro(custo_total), "historico acumulado"),
            (
                "Custo corretivo",
                formatar_numero(kpi.corrective_cost_share_pct(custo_corretivo, custo_total), 1, "%"),
                "quanto foi reativo",
            ),
            (
                "Producao perdida",
                formatar_inteiro(ativos["total_production_lost"].sum()),
                "volume",
            ),
            (
                "Custo por hora parada",
                formatar_dinheiro(
                    kpi.cost_per_downtime_hour(custo_corretivo, float(ativos["total_downtime_hours_corrective"].sum()))
                ),
                "so ordens de breakdown",
            ),
        ]
    )

    st.divider()
    esq, dir_ = st.columns(2, gap="large")

    with esq:
        st.subheader("Por elemento de custo")
        # `mart_maintenance_cost_breakdown` ja traz o cadastro (plant_code,
        # equipment_type, criticality), entao o filtro se aplica direto.
        composicao = data.aplicar_filtros(data.custo_por_elemento(), **filtros)
        por_categoria = composicao.groupby("cost_category", dropna=False)["total_amount"].sum().reset_index()
        por_categoria["categoria"] = (
            por_categoria["cost_category"].map(ROTULO_CATEGORIA).fillna(por_categoria["cost_category"])
        )
        st.altair_chart(
            charts.barras_por_categoria(
                por_categoria,
                "categoria",
                "total_amount",
                "Categoria",
                "Custo (R$)",
                ",.0f",
                paleta,
                horizontal=True,
                altura=240,
            ),
            width="stretch",
            theme=None,
        )
        st.caption(
            "Barras, nao rosca: a leitura aqui e comparar magnitude entre quatro "
            "categorias, e barra faz isso melhor do que angulo."
        )

    with dir_:
        st.subheader("Preventivo contra corretivo, por planta")
        empilhado = _empilhado_por_planta(ativos)
        st.altair_chart(charts.empilhado_por_tipo(empilhado, paleta), width="stretch", theme=None)
        st.caption(
            "Planta com pilha dominada por corretiva esta pagando para remediar. "
            "E o mesmo dinheiro, gasto no pior momento."
        )

    st.divider()
    st.subheader(f"Os {TOPO_OFENSORES} ativos mais caros")
    ofensores = ativos.nlargest(TOPO_OFENSORES, "total_cost")[["asset_id", "plant_code", "total_cost"]].reset_index(
        drop=True
    )
    st.altair_chart(
        charts.barras_por_categoria(
            ofensores,
            "asset_id",
            "total_cost",
            "Ativo",
            "Custo total (R$)",
            ",.0f",
            paleta,
            horizontal=True,
            altura=420,
        ),
        width="stretch",
        theme=None,
    )

    vista_de_tabela(
        {
            "Por elemento de custo": por_categoria[["categoria", "total_amount"]],
            "Por planta e tipo": empilhado[["plant_code", "tipo", "valor"]],
            f"Top {TOPO_OFENSORES} ofensores": ofensores,
        }
    )

    with st.expander("A ressalva do custo por hora parada"):
        st.markdown(
            """
`Custo por hora parada` usa custo **corretivo** no numerador, enquanto o mart
usa custo de **breakdown**. Nos dados atuais os dois coincidem, porque o gerador
marca `breakdown_indicator = true` em toda ordem corretiva.

Bastaria uma corretiva nao-emergencial para a razao passar a superestimar: o
numerador cresceria sem que o denominador crescesse junto. A ressalva esta
registrada aqui, na medida DAX equivalente do Power BI e na macro dbt -- nos
tres lugares onde alguem poderia ler o numero sem saber disso.
"""
        )


main()
