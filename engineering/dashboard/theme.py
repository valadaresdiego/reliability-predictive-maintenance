"""Paleta do painel, em claro e escuro.

Os valores nao foram escolhidos por gosto: cada conjunto passou no validador de
paleta (banda de luminosidade, piso de croma, separacao sob daltonismo,
contraste contra a superficie) nos DOIS modos. O tema escuro tem passos
proprios -- nao e o claro invertido.

Regras que os nomes abaixo carregam:

- `CATEGORICO` e IDENTIDADE (tipo de ordem). Slots em ordem fixa, nunca
  ciclados: a ordem e o mecanismo de seguranca sob daltonismo, nao estetica.
- `ORDINAL_CRITICIDADE` e uma escala ORDENADA (baixa < media < alta), entao e
  uma rampa de um tom so, do claro ao escuro -- nao tres cores distintas.
- `SEQUENCIAL` e MAGNITUDE (contagem no mapa de calor): um tom, claro->escuro.
- `STATUS` significa estado (bom/ruim) e nunca e reaproveitado como "serie 4".
  Sempre acompanha rotulo em texto: no tema claro, `warning` e `serious` ficam
  abaixo de 3:1 contra a superficie de proposito, e o rotulo e a mitigacao.

As superficies sao as do PROPRIO Streamlit (`#ffffff` e `#0e1117`), nao cores
parecidas escolhidas a parte. O motivo e concreto: o respiro de 2px entre
segmentos empilhados e desenhado NA cor da superficie, justamente para virar
espaco vazio. Uma cor so parecida vira um risco visivel em vez de espaco, e o
grafico ganha contornos que ninguem pediu. A paleta foi revalidada contra estas
superficies, nos dois modos.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Paleta:
    modo: str
    superficie: str
    tinta_primaria: str
    tinta_secundaria: str
    tinta_suave: str
    grade: str
    eixo: str
    categorico: tuple[str, ...]
    ordinal_criticidade: tuple[str, ...]
    sequencial: tuple[str, ...]
    status: dict[str, str]

    @property
    def status_por_faixa(self) -> dict[str, str]:
        """Faixa de risco -> cor de status.

        As chaves sao as que a macro dbt `asset_risk.sql` realmente emite, em
        portugues. `sem_previsao` NAO recebe cor de status: ausencia de previsao
        nao e um nivel de risco, e pinta-la de verde ou amarelo afirmaria algo
        que o modelo nao disse. Fica em tinta neutra.
        """
        return {
            "critico": self.status["critical"],
            "alto": self.status["serious"],
            "medio": self.status["warning"],
            "baixo": self.status["good"],
            "sem_previsao": self.tinta_suave,
        }


# Status e fixo: nao muda entre temas. Os quatro passos limpam 3:1 no escuro; no
# claro, dois ficam abaixo por design, e o par icone+rotulo e a mitigacao.
_STATUS = {
    "good": "#0ca30c",
    "warning": "#fab219",
    "serious": "#ec835a",
    "critical": "#d03b3b",
}

CLARO = Paleta(
    modo="light",
    superficie="#ffffff",
    tinta_primaria="#0b0b0b",
    tinta_secundaria="#52514e",
    tinta_suave="#898781",
    grade="#e1e0d9",
    eixo="#c3c2b7",
    categorico=("#2a78d6", "#eb6834", "#1baf7a"),
    ordinal_criticidade=("#86b6ef", "#3987e5", "#1c5cab"),
    sequencial=("#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"),
    status=_STATUS,
)

ESCURO = Paleta(
    modo="dark",
    superficie="#0e1117",
    tinta_primaria="#ffffff",
    tinta_secundaria="#c3c2b7",
    tinta_suave="#898781",
    grade="#2c2c2a",
    eixo="#383835",
    categorico=("#3987e5", "#d95926", "#199e70"),
    ordinal_criticidade=("#b7d3f6", "#5598e7", "#184f95"),
    sequencial=("#0d366b", "#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb"),
    status=_STATUS,
)

# Ambas as escalas sao ORDENADAS; a ordem aqui e a do dominio, nunca alfabetica.
#
# Atencao ao idioma, que nao e uniforme e nao adianta "consertar" aqui:
# `criticality` vem do seed `equipment_types.csv` em INGLES, e `risk_band` e
# produzida pela macro dbt `asset_risk.sql` em PORTUGUES. Sao vocabularios de
# fontes diferentes, e o painel tem que falar os dois como eles sao. Traduzir
# por conta propria daria mapeamento vazio -- toda faixa viraria nulo no
# grafico. `tests/test_dashboard_theme.py` compara estas tuplas com o SQL da
# macro para que a divergencia apareca como teste vermelho, nao como painel
# estranho.
ORDEM_CRITICIDADE = ("low", "medium", "high")
ORDEM_FAIXA_RISCO = ("baixo", "medio", "alto", "critico", "sem_previsao")
ORDEM_TIER = ("P1", "P2", "P3", "P4")

ROTULO_CRITICIDADE = {"low": "Baixa", "medium": "Media", "high": "Alta"}
ROTULO_FAIXA_RISCO = {
    "baixo": "Baixo",
    "medio": "Medio",
    "alto": "Alto",
    "critico": "Critico",
    "sem_previsao": "Sem previsao",
}
ROTULO_TIPO_ORDEM = {
    "preventive": "Preventiva",
    "predictive": "Preditiva",
    "corrective": "Corretiva",
}


def paleta_ativa() -> Paleta:
    """Le o tema do Streamlit em tempo de execucao, com queda para o claro.

    `st.context.theme` nao existe em todas as versoes nem fora de um script em
    execucao, entao a falha e silenciosa e o padrao e o claro.
    """
    try:
        import streamlit as st

        tipo = getattr(getattr(st, "context", None), "theme", None)
        if tipo is not None and getattr(tipo, "type", None) == "dark":
            return ESCURO
    except Exception:  # noqa: BLE001 - tema e cosmetico; nunca deve derrubar o painel
        pass
    return CLARO
