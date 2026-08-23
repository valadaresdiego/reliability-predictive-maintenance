"""Leitura dos marts para o painel.

O painel le os marts do dbt DIRETO do Postgres, nao pela API. A divisao e:
API = serving de modelo (`/predict`, que resolve versao no registry do
MLflow); painel = leitura analitica. Ter duas formas de ler a mesma tabela
seria pior do que ter uma so -- e a regra de negocio ja esta no dbt, entao nao
ha logica para compartilhar, so SQL.

Nada aqui filtra: as funcoes trazem o mart inteiro e o cache do Streamlit
segura. Sao tabelas pequenas (497 ativos, 248 pontuados, serie mensal na casa
dos milhares) e filtrar em pandas mantem os filtros da interface instantaneos,
sem ida ao banco a cada clique.
"""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
import streamlit as st

from engineering.common import db

SCHEMA_MARTS = "staging_marts"
TTL_SEGUNDOS = 600


def _converter_decimais(df: pd.DataFrame) -> pd.DataFrame:
    """Converte colunas `Decimal` para float.

    O psycopg2 devolve `numeric` do Postgres como `decimal.Decimal`, e o pandas
    guarda isso como coluna `object`. Duas coisas quebram por causa disso:

    - O Altair embute os dados no spec Vega e falha com "unsupported type
      Decimal" -- o grafico simplesmente nao renderiza.
    - Agregacoes ficam lentas e misturam Decimal com float nas contas de KPI.

    Decimal existe para nao perder precisao em dinheiro, o que faz sentido no
    banco. No painel os numeros vao para grafico e para cartao arredondado,
    entao float e o tipo certo -- e a conversao fica em UM lugar.
    """
    for coluna in df.columns:
        if df[coluna].dtype != "object":
            continue
        amostra = df[coluna].dropna()
        if not amostra.empty and isinstance(amostra.iloc[0], Decimal):
            df[coluna] = df[coluna].astype(float)
    return df


def _ler(tabela: str) -> pd.DataFrame:
    # db.read_table usa SQLAlchemy Core, nao pandas.read_sql -- o projeto roda
    # com SQLAlchemy 1.4 no Airflow e 2.x no host, e read_sql se comporta
    # diferente entre as duas.
    return _converter_decimais(db.read_table(tabela, schema=SCHEMA_MARTS))


@st.cache_data(ttl=TTL_SEGUNDOS, show_spinner="Lendo saude dos ativos...")
def saude_dos_ativos() -> pd.DataFrame:
    """`mart_asset_health`: risco previsto e prioridade dos ativos EM OPERACAO."""
    return _ler("mart_asset_health")


@st.cache_data(ttl=TTL_SEGUNDOS, show_spinner="Lendo confiabilidade por ativo...")
def confiabilidade_por_ativo() -> pd.DataFrame:
    """`mart_reliability_by_asset`: cadastro, somas brutas e razoes por ativo."""
    return _ler("mart_reliability_by_asset")


@st.cache_data(ttl=TTL_SEGUNDOS, show_spinner="Lendo serie mensal...")
def confiabilidade_mensal() -> pd.DataFrame:
    """`mart_reliability_monthly`: grao `asset_id x year_month`."""
    return _ler("mart_reliability_monthly")


@st.cache_data(ttl=TTL_SEGUNDOS, show_spinner="Lendo composicao de custo...")
def custo_por_elemento() -> pd.DataFrame:
    """`mart_maintenance_cost_breakdown`: grao `asset_id x cost_element`."""
    return _ler("mart_maintenance_cost_breakdown")


def frota() -> pd.DataFrame:
    """Base da pagina 1.

    E `mart_asset_health` puro, sem juncao. O mart ja junta `dim_asset` e
    `mart_reliability_by_asset` -- traz planta, tipo, criticidade e custo junto
    com o risco previsto.

    Juntar de novo aqui seria pior do que redundante: as colunas colidiriam,
    o pandas criaria `plant_code_x` / `plant_code_y`, e o filtro deixaria de
    encontrar `plant_code`. Nao daria erro; daria numero errado.
    """
    return saude_dos_ativos()


def opcoes_de_filtro() -> dict[str, list[str]]:
    """Valores possiveis de cada filtro, vindos de DUAS populacoes diferentes.

    Planta e criticidade saem da frota inteira (497 ativos), porque as paginas
    de confiabilidade e custo falam dela. Ja `priority_tier` so existe para os
    ativos EM OPERACAO (248): os do split `train` do C-MAPSS rodaram ate a
    falha, sao historico, e nao tem risco previsto nem prioridade.

    Montar as duas listas da mesma tabela deixaria de fora as plantas que hoje
    so tem ativo historico -- e um filtro que esconde opcao e um filtro que
    mente.
    """
    ativos = confiabilidade_por_ativo()
    saude = saude_dos_ativos()
    return {
        "plantas": sorted(ativos["plant_code"].dropna().unique().tolist()),
        "criticidades": sorted(ativos["criticality"].dropna().unique().tolist()),
        "tiers": sorted(saude["priority_tier"].dropna().unique().tolist()),
    }


def aplicar_filtros(
    df: pd.DataFrame,
    plantas: list[str] | None = None,
    criticidades: list[str] | None = None,
    tiers: list[str] | None = None,
) -> pd.DataFrame:
    """Aplica o mesmo recorte a qualquer tabela que tenha as colunas.

    Uma unica funcao para todas as paginas: filtro por pagina e como dois
    paineis mostrarem numeros diferentes para a mesma pergunta.
    """
    recorte = df
    for coluna, valores in (
        ("plant_code", plantas),
        ("criticality", criticidades),
        ("priority_tier", tiers),
    ):
        if valores and coluna in recorte.columns:
            recorte = recorte[recorte[coluna].isin(valores)]
    return recorte
