"""Pecas de interface reusadas pelas tres paginas.

Duas regras de composicao que os helpers impoem:

- **Uma barra de filtros so**, acima de tudo que ela recorta, e compartilhada
  entre paginas pelo `session_state`. Filtro por grafico -- ou por pagina -- e
  como dois numeros diferentes para a mesma pergunta no mesmo painel.
- **Toda pagina tem vista de tabela.** Tooltip nunca pode ser o unico caminho
  ate um valor: leitor de tela, impressao e daltonismo severo dependem disso.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from engineering.dashboard.theme import (
    ORDEM_CRITICIDADE,
    ORDEM_TIER,
    ROTULO_CRITICIDADE,
)

CHAVE_PLANTAS = "filtro_plantas"
CHAVE_CRITICIDADES = "filtro_criticidades"
CHAVE_TIERS = "filtro_tiers"


def configurar_pagina(titulo: str) -> None:
    st.set_page_config(
        page_title=f"{titulo} - Manutencao Preditiva",
        page_icon=":material/precision_manufacturing:",
        layout="wide",
    )


def formatar_dinheiro(valor: float | None) -> str:
    if valor is None or pd.isna(valor):
        return "--"
    if abs(valor) >= 1_000_000:
        return f"R$ {valor / 1_000_000:,.1f}M"
    # Abrevia so a partir de 10 mil: "R$ 1k" para 1.043 esconde mais do que
    # economiza -- o leitor perde a ordem de grandeza exata sem ganhar nada.
    if abs(valor) >= 10_000:
        return f"R$ {valor / 1_000:,.0f}k"
    return f"R$ {valor:,.0f}".replace(",", ".")


def formatar_inteiro(valor: float | None) -> str:
    if valor is None or pd.isna(valor):
        return "--"
    return f"{int(valor):,}".replace(",", ".")


def formatar_numero(valor: float | None, casas: int = 1, sufixo: str = "") -> str:
    """Formata uma razao, distinguindo 'indefinido' de zero.

    `--` significa denominador zero: um ativo sem falha registrada nao tem MTBF
    igual a zero, tem MTBF indefinido. Mostrar 0 ali seria mentir.
    """
    if valor is None or pd.isna(valor):
        return "--"
    # pt-BR: milhar com ponto, decimal com virgula. O `X` intermediario evita
    # trocar os dois separadores um por cima do outro.
    bruto = f"{valor:,.{casas}f}"
    return bruto.replace(",", "X").replace(".", ",").replace("X", ".") + sufixo


def barra_de_filtros(opcoes: dict[str, list[str]]) -> dict[str, list[str]]:
    """Filtros no topo, persistidos entre paginas pelas chaves do session_state.

    Criticidade e prioridade aparecem na ordem do dominio (baixa->alta, P1->P4),
    nunca em ordem alfabetica: "alta, baixa, media" faz o leitor parar para
    reordenar mentalmente uma escala que ja tem ordem.
    """
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        plantas = opcoes.get("plantas", [])
        disponiveis_crit = set(opcoes.get("criticidades", []))
        criticidades = [c for c in ORDEM_CRITICIDADE if c in disponiveis_crit]
        disponiveis_tier = set(opcoes.get("tiers", []))
        tiers = [t for t in ORDEM_TIER if t in disponiveis_tier]

        with c1:
            sel_plantas = st.multiselect("Planta", plantas, key=CHAVE_PLANTAS, placeholder="Todas")
        with c2:
            sel_crit = st.multiselect(
                "Criticidade",
                criticidades,
                key=CHAVE_CRITICIDADES,
                format_func=lambda c: ROTULO_CRITICIDADE.get(c, c),
                placeholder="Todas",
            )
        with c3:
            sel_tiers = st.multiselect("Prioridade", tiers, key=CHAVE_TIERS, placeholder="Todas")

    return {"plantas": sel_plantas, "criticidades": sel_crit, "tiers": sel_tiers}


def filtros_atuais() -> dict[str, list[str]]:
    """Le os filtros ja escolhidos, para paginas que nao redesenham a barra."""
    return {
        "plantas": st.session_state.get(CHAVE_PLANTAS, []),
        "criticidades": st.session_state.get(CHAVE_CRITICIDADES, []),
        "tiers": st.session_state.get(CHAVE_TIERS, []),
    }


def linha_de_indicadores(indicadores: list[tuple[str, str, str | None]]) -> None:
    """Fileira de numeros de destaque.

    Sao numeros, nao graficos: um valor unico vira cartao, nunca um grafico de
    barra de uma barra so.
    """
    colunas = st.columns(len(indicadores))
    for coluna, (rotulo, valor, ajuda) in zip(colunas, indicadores, strict=True):
        with coluna:
            st.metric(rotulo, valor)
            if ajuda:
                st.caption(ajuda)


def vista_de_tabela(tabelas: dict[str, pd.DataFrame]) -> None:
    """Equivalente textual dos graficos da pagina."""
    with st.expander("Vista de tabela (todos os valores dos graficos acima)"):
        st.caption("Existe porque cor e tooltip nao podem ser o unico caminho ate um numero.")
        for nome, tabela in tabelas.items():
            st.markdown(f"**{nome}**")
            st.dataframe(tabela, hide_index=True, width="stretch")


def aviso_sem_dados() -> None:
    st.warning("Nenhum ativo atende aos filtros selecionados. Limpe um filtro para voltar.")
