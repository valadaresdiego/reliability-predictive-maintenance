"""Politica de promocao: qual modelo vai para producao.

Vive em modulo proprio, e nao dentro de train.py, porque duas partes precisam
concordar sobre a resposta -- o treino, que registra o modelo no MLflow, e o
relatorio, que publica qual foi promovido. Duas implementacoes da mesma regra
divergiriam em silencio, e o sintoma seria a documentacao anunciar um modelo
diferente do que esta servindo.

A regra tem dois passos, e o segundo e o que costuma faltar em projeto de ML:

1. **Score assimetrico do C-MAPSS ordena.** RMSE trata prever cedo e prever
   tarde como o mesmo erro; em manutencao preditiva nao sao. Prever tarde
   significa a turbina falhar antes de a equipe chegar (parada nao programada,
   perda de producao); prever cedo apenas antecipa uma intervencao ja
   planejada.

2. **Entre os praticamente empatados, ganha o mais barato de operar.** O melhor
   numero absoluto nem sempre e o melhor modelo para colocar em producao: um
   ganho de 1% que custa manter uma janela de historico por ativo na inferencia
   e um mau negocio.

O passo 2 e uma REGRA, nao um hardcode. Se o modelo sequencial um dia ganhar
por margem larga -- acima da tolerancia --, ele volta a ser promovido
automaticamente. A tolerancia e o que torna auditavel a frase "ganho marginal
nao justifica complexidade operacional", que sem ela seria so uma opiniao
aplicada caso a caso.
"""
import pandas as pd

TABULAR = "tabular"
SEQUENCE = "sequence"

# Quanto pior que o melhor score um modelo pode ser e ainda ser considerado
# equivalente na pratica. 5% e uma margem estreita de proposito: ela existe
# para absorver ruido de avaliacao (248 unidades de teste), nao para justificar
# escolher um modelo materialmente pior.
SERVING_SCORE_TOLERANCE = 0.05

# Custo de operar cada familia na inferencia. O que separa as duas nao e tempo
# de treino, e o FORMATO DA ENTRADA:
#
# - tabular  -> uma linha por ativo. Basta o ultimo ciclo lido.
# - sequence -> uma janela de 30 ciclos por ativo. Obriga a manter historico
#               recente disponivel no momento da predicao, e reprocessar um
#               ativo isolado deixa de ser trivial.
#
# E por isso que a ordem importa mais que a diferenca numerica entre elas.
SERVING_COST = {TABULAR: 1, SEQUENCE: 2}

SCORE_COLUMN = "test_cmapss_score"


def select_serving_model(summary: pd.DataFrame) -> pd.Series:
    """Modelo a promover, a partir da tabela de resultados de uma execucao.

    Espera as colunas `model`, `family` e `test_cmapss_score`.
    """
    ranked = summary.sort_values(SCORE_COLUMN)
    best_score = float(ranked.iloc[0][SCORE_COLUMN])

    # <= e nao <: com score perfeito (0) a tolerancia multiplicativa colapsa
    # para zero, e o melhor modelo precisa continuar elegivel a si mesmo.
    equivalent = ranked[ranked[SCORE_COLUMN] <= best_score * (1 + SERVING_SCORE_TOLERANCE)]

    with_cost = equivalent.assign(
        _serving_cost=equivalent["family"].map(SERVING_COST).fillna(max(SERVING_COST.values()))
    )
    return with_cost.sort_values(["_serving_cost", SCORE_COLUMN]).iloc[0].drop("_serving_cost")


def promotion_rationale(summary: pd.DataFrame) -> dict:
    """Numeros que explicam a escolha, para o relatorio nao repetir a logica.

    Devolve o modelo promovido, o de melhor score e a distancia entre eles --
    que e o que torna a decisao verificavel por quem le, em vez de uma
    afirmacao a ser aceita.
    """
    promoted = select_serving_model(summary)
    best = summary.sort_values(SCORE_COLUMN).iloc[0]
    best_score = float(best[SCORE_COLUMN])
    gap = (float(promoted[SCORE_COLUMN]) - best_score) / best_score if best_score else 0.0

    return {
        "promoted": promoted,
        "best_by_score": best,
        "gap_to_best": gap,
        "traded_complexity": promoted["model"] != best["model"],
        "tolerance": SERVING_SCORE_TOLERANCE,
    }
