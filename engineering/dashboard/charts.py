"""Graficos Altair do painel.

Tres regras que valem mais do que a aparencia e que os construtores abaixo
garantem por construcao:

1. **Nunca dois eixos Y no mesmo grafico.** O alinhamento entre duas escalas e
   arbitrario, entao o grafico inventa uma correlacao que nao esta no dado.
   Disponibilidade e custo sao duas series de grandezas diferentes: viram dois
   graficos, nao dois eixos.
2. **Cor segue a entidade, nunca a posicao no ranking.** Filtrar uma serie nao
   pode repintar as que sobraram -- quem aprendeu "corretiva e laranja" seria
   enganado.
3. **Uma serie so nao leva legenda**; o titulo ja a nomeia. Legenda existe a
   partir de duas.

Toda marca leva tooltip, e todo grafico tem uma vista de tabela ao lado (nas
paginas), porque tooltip nunca pode ser o UNICO jeito de ler um valor.
"""

from __future__ import annotations

import altair as alt
import pandas as pd

from engineering.dashboard.theme import (
    ORDEM_CRITICIDADE,
    ORDEM_FAIXA_RISCO,
    ROTULO_CRITICIDADE,
    ROTULO_FAIXA_RISCO,
    Paleta,
)

ALTURA_PADRAO = 300
LARGURA_LINHA = 2
TAMANHO_MARCADOR = 90  # area; ~10px de diametro, acima do piso de 8px
RAIO_PONTA = 4
RESPIRO = 2
# Fracao da banda que fica VAZIA entre barras. Alto de proposito: barra fina
# le melhor que bloco grosso, e o comprimento continua sendo o mesmo dado.
PADDING_BARRA = 0.45


def _somente(df: pd.DataFrame, colunas: list[str]) -> pd.DataFrame:
    """Reduz o quadro as colunas que o grafico usa, antes de virar spec Vega.

    Nao e microtimizacao. O Altair embute os DADOS no spec, entao mandar o
    quadro inteiro tem duas consequencias concretas: o spec cresce com colunas
    que ninguem le, e qualquer coluna de tipo nao suportado quebra a
    serializacao. `mart_reliability_by_asset` tem `install_date`, e foi
    exatamente isso -- "unsupported type date" -- que derrubou a renderizacao da
    dispersao.
    """
    presentes = [c for c in colunas if c in df.columns]
    return df[presentes]


def _configurar(grafico: alt.Chart, p: Paleta) -> alt.Chart:
    """Cromo recessivo: grade e eixos em fio de cabelo, um tom acima da superficie."""
    return (
        # Sem preenchimento: o grafico assume o fundo da pagina. Pintar aqui
        # criaria um retangulo visivel em volta da area de plotagem, porque os
        # rotulos de eixo ficam FORA dela.
        grafico.configure_view(strokeWidth=0, fill=None)
        .configure_axis(
            gridColor=p.grade,
            gridWidth=1,
            domainColor=p.eixo,
            tickColor=p.eixo,
            labelColor=p.tinta_suave,
            titleColor=p.tinta_secundaria,
            labelFontSize=11,
            titleFontSize=11,
            titleFontWeight="normal",
        )
        .configure_legend(
            labelColor=p.tinta_secundaria,
            titleColor=p.tinta_secundaria,
            labelFontSize=11,
            titleFontSize=11,
            titleFontWeight="normal",
        )
        .configure_title(color=p.tinta_primaria, fontSize=13, fontWeight=600, anchor="start")
    )


def matriz_de_risco(df: pd.DataFrame, p: Paleta) -> alt.Chart:
    """Mapa de calor faixa de risco x criticidade, valor = contagem de ativos.

    A contagem e MAGNITUDE, entao a cor e uma rampa de um tom so. A contagem
    tambem aparece escrita em cada celula: cor sozinha nao pode carregar o
    numero, e no tema claro os passos mais claros ficam perto da superficie.
    """
    df = _somente(df, ["rotulo_risco", "rotulo_criticidade", "n_ativos"])
    base = alt.Chart(df).encode(
        x=alt.X(
            "rotulo_criticidade:N",
            title="Criticidade",
            sort=[ROTULO_CRITICIDADE[c] for c in ORDEM_CRITICIDADE],
            axis=alt.Axis(labelAngle=0),
        ),
        y=alt.Y(
            "rotulo_risco:N",
            title="Faixa de risco",
            sort=[ROTULO_FAIXA_RISCO[f] for f in reversed(ORDEM_FAIXA_RISCO)],
        ),
    )
    celulas = base.mark_rect(stroke=p.superficie, strokeWidth=RESPIRO, cornerRadius=RAIO_PONTA).encode(
        color=alt.Color(
            "n_ativos:Q",
            title="Ativos",
            scale=alt.Scale(range=list(p.sequencial)),
            legend=alt.Legend(orient="right"),
        ),
        tooltip=[
            alt.Tooltip("rotulo_risco:N", title="Risco"),
            alt.Tooltip("rotulo_criticidade:N", title="Criticidade"),
            alt.Tooltip("n_ativos:Q", title="Ativos", format=",d"),
        ],
    )
    # `float(...)` nao e decorativo: um numpy.int64 entra na expressao Vega como
    # um literal que o parser rejeita ("Illegal callee type: MemberExpression"),
    # e o grafico nao renderiza. O AppTest nao pega isso -- ele executa o script
    # mas nao renderiza Vega.
    limiar_texto_claro = float(df["n_ativos"].max()) * 0.6
    rotulos = base.mark_text(fontSize=12, fontWeight=600).encode(
        text=alt.Text("n_ativos:Q", format=",d"),
        # O texto usa tinta, nunca a cor da serie -- mas precisa virar claro
        # sobre as celulas escuras do topo da rampa.
        color=alt.condition(
            alt.datum.n_ativos > limiar_texto_claro,
            alt.value(p.superficie),
            alt.value(p.tinta_primaria),
        ),
    )
    return _configurar((celulas + rotulos).properties(height=260), p)


def serie_mensal(df: pd.DataFrame, coluna: str, titulo: str, formato: str, p: Paleta) -> alt.Chart:
    """Uma serie ao longo do tempo. Uma metrica por grafico, um eixo por grafico."""
    df = _somente(df, ["year_month", coluna])
    linha = (
        alt.Chart(df)
        .mark_line(
            strokeWidth=LARGURA_LINHA,
            point=alt.OverlayMarkDef(size=TAMANHO_MARCADOR, stroke=p.superficie, strokeWidth=RESPIRO),
            color=p.categorico[0],
        )
        .encode(
            x=alt.X("year_month:T", title=None, axis=alt.Axis(format="%b/%y")),
            y=alt.Y(f"{coluna}:Q", title=titulo, scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("year_month:T", title="Mes", format="%b/%Y"),
                alt.Tooltip(f"{coluna}:Q", title=titulo, format=formato),
            ],
        )
        .properties(height=ALTURA_PADRAO, title=titulo)
    )
    return _configurar(linha, p)


def barras_por_categoria(
    df: pd.DataFrame,
    categoria: str,
    valor: str,
    titulo_categoria: str,
    titulo_valor: str,
    formato: str,
    p: Paleta,
    horizontal: bool = False,
    altura: int = ALTURA_PADRAO,
) -> alt.Chart:
    """Comparacao de magnitude com UMA serie: um tom so para todas as barras.

    Nao usa rampa por valor. Pintar a barra maior mais escura duplica no canal
    de cor o que o comprimento da barra ja diz, e gasta o unico canal livre.
    """
    tooltip = [
        alt.Tooltip(f"{categoria}:N", title=titulo_categoria),
        alt.Tooltip(f"{valor}:Q", title=titulo_valor, format=formato),
    ]
    marca = alt.Chart(_somente(df, [categoria, valor])).mark_bar(
        color=p.categorico[0],
        cornerRadiusEnd=RAIO_PONTA,
        stroke=p.superficie,
        strokeWidth=RESPIRO,
    )
    if horizontal:
        grafico = marca.encode(
            y=alt.Y(f"{categoria}:N", title=None, sort="-x", scale=alt.Scale(paddingInner=PADDING_BARRA)),
            x=alt.X(f"{valor}:Q", title=titulo_valor, axis=alt.Axis(format="~s")),
            tooltip=tooltip,
        )
    else:
        grafico = marca.encode(
            x=alt.X(
                f"{categoria}:N",
                title=titulo_categoria,
                sort="-y",
                axis=alt.Axis(labelAngle=0),
                scale=alt.Scale(paddingInner=PADDING_BARRA),
            ),
            y=alt.Y(f"{valor}:Q", title=titulo_valor, axis=alt.Axis(format="~s")),
            tooltip=tooltip,
        )
    return _configurar(grafico.properties(height=altura), p)


def empilhado_por_tipo(df: pd.DataFrame, p: Paleta) -> alt.Chart:
    """Custo por planta, empilhado por tipo de ordem.

    Tres series de IDENTIDADE (preventiva/preditiva/corretiva) -> paleta
    categorica, em ordem fixa. O `stroke` na cor da superficie e o respiro de
    2px entre segmentos; nao e contorno para separar marca.
    """
    ordem = ["Preventiva", "Preditiva", "Corretiva"]
    df = _somente(df, ["plant_code", "tipo", "valor", "ordem"])
    grafico = (
        alt.Chart(df)
        .mark_bar(cornerRadiusEnd=RAIO_PONTA, stroke=p.superficie, strokeWidth=RESPIRO)
        .encode(
            x=alt.X(
                "plant_code:N",
                title="Planta",
                axis=alt.Axis(labelAngle=0),
                scale=alt.Scale(paddingInner=PADDING_BARRA),
            ),
            y=alt.Y("valor:Q", title="Custo (R$)", stack="zero", axis=alt.Axis(format="~s")),
            color=alt.Color(
                "tipo:N",
                title="Tipo de ordem",
                scale=alt.Scale(domain=ordem, range=list(p.categorico)),
                sort=ordem,
            ),
            order=alt.Order("ordem:Q"),
            tooltip=[
                alt.Tooltip("plant_code:N", title="Planta"),
                alt.Tooltip("tipo:N", title="Tipo"),
                alt.Tooltip("valor:Q", title="Custo", format=",.0f"),
            ],
        )
        .properties(height=ALTURA_PADRAO)
    )
    return _configurar(grafico, p)


def dispersao_confiabilidade_custo(df: pd.DataFrame, p: Paleta) -> alt.Chart:
    """MTBF contra custo por hora parada, um ponto por ativo.

    Criticidade e uma escala ORDENADA (baixa < media < alta), entao a cor e uma
    rampa de um tom so em tres passos -- nao tres cores distintas, que sugeririam
    categorias sem ordem.

    Leitura: canto inferior direito e o ativo saudavel (falha pouco, custa pouco
    quando para). Superior esquerdo e o que drena dinheiro.

    Duas decisoes vieram de OLHAR o grafico renderizado com os 497 ativos reais,
    nao de teoria:

    - **As linhas de mediana existem porque sem elas nao ha quadrante.** A frase
      "canto inferior direito" so tem sentido se houver uma divisa; sem
      referencia, 497 pontos sao uma nuvem e o leitor nao sabe onde comeca o
      "bom".
    - **Marcador menor e mais transparente.** Na primeira versao os circulos se
      cobriam a ponto de virar mancha solida no centro, que e onde esta a
      maioria dos ativos -- justamente a regiao que mais precisava ser legivel.
    """
    df = _somente(
        df,
        [
            "asset_id",
            "plant_code",
            "rotulo_criticidade",
            "mtbf_days",
            "cost_per_downtime_hour",
            "total_production_lost",
        ],
    )
    mediana_x = float(df["mtbf_days"].median())
    mediana_y = float(df["cost_per_downtime_hour"].median())

    grafico = (
        alt.Chart(df)
        .mark_circle(stroke=p.superficie, strokeWidth=1, opacity=0.6)
        .encode(
            x=alt.X("mtbf_days:Q", title="MTBF (dias)", scale=alt.Scale(zero=False)),
            y=alt.Y(
                "cost_per_downtime_hour:Q",
                title="Custo por hora parada (R$)",
                axis=alt.Axis(format="~s"),
            ),
            size=alt.Size(
                "total_production_lost:Q",
                title="Producao perdida",
                scale=alt.Scale(range=[25, 260]),
                legend=alt.Legend(format="~s"),
            ),
            color=alt.Color(
                "rotulo_criticidade:N",
                title="Criticidade",
                scale=alt.Scale(
                    domain=[ROTULO_CRITICIDADE[c] for c in ORDEM_CRITICIDADE],
                    range=list(p.ordinal_criticidade),
                ),
            ),
            tooltip=[
                alt.Tooltip("asset_id:N", title="Ativo"),
                alt.Tooltip("plant_code:N", title="Planta"),
                alt.Tooltip("rotulo_criticidade:N", title="Criticidade"),
                alt.Tooltip("mtbf_days:Q", title="MTBF (dias)", format=",.1f"),
                alt.Tooltip("cost_per_downtime_hour:Q", title="Custo/hora", format=",.0f"),
                alt.Tooltip("total_production_lost:Q", title="Producao perdida", format=",.0f"),
            ],
        )
        .properties(height=380)
    )

    # Regras de mediana: sao LIMIARES, nao grade -- por isso tem tratamento
    # proprio (tinta suave, sobre a grade) em vez de virarem mais uma linha do
    # fundo. Dividem o plano nos quatro quadrantes que a legenda da pagina cita.
    base = alt.Chart(pd.DataFrame({"x": [mediana_x], "y": [mediana_y]}))
    regra_x = base.mark_rule(color=p.tinta_suave, strokeWidth=1, opacity=0.9).encode(x="x:Q")
    regra_y = base.mark_rule(color=p.tinta_suave, strokeWidth=1, opacity=0.9).encode(y="y:Q")

    return _configurar(regra_x + regra_y + grafico, p)
