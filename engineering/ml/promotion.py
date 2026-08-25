"""Politica de promocao: qual modelo vai para producao.

Vive em modulo proprio, e nao dentro de train.py, porque duas partes precisam
concordar sobre a resposta -- o treino, que registra o modelo no MLflow, e o
relatorio, que publica qual foi promovido. Duas implementacoes da mesma regra
divergiriam em silencio, e o sintoma seria a documentacao anunciar um modelo
diferente do que esta servindo.

A regra tem dois passos, e o segundo e o que costuma faltar em projeto de ML:

1. **Score assimetrico do C-MAPSS ordena, medido na VALIDACAO CRUZADA.** RMSE
   trata prever cedo e prever tarde como o mesmo erro; em manutencao preditiva
   nao sao. Prever tarde significa a turbina falhar antes de a equipe chegar
   (parada nao programada, perda de producao); prever cedo apenas antecipa uma
   intervencao ja planejada.

   **Por que a validacao cruzada e nao o teste.** Escolher o vencedor pela
   metrica de teste e depois reportar essa mesma metrica torna o numero do
   vencedor otimista por construcao: entre modelos proximos, parte da vantagem
   e sorte na amostra de teste, e a selecao captura essa sorte. O teste passa a
   nao ser mais um conjunto nunca visto -- foi visto, pela decisao.

   Aqui a decisao usa `cv_cmapss_score_per_unit`, medido em motores que ficaram
   de fora de cada fold. O teste fica reservado para UMA coisa: reportar o
   desempenho do modelo ja escolhido. E o que mantem o numero publicado
   honesto.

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

# RESTRICAO OPERACIONAL: familias que a inferencia sabe servir hoje.
#
# `engineering/ml/score.py` pontua a frota a partir de UMA LINHA por ativo (o
# ultimo ciclo lido). Nao existe caminho ali para montar a janela de 30 ciclos
# que um modelo sequencial exige, e o proprio `_score_rul` recusa esse caso de
# proposito em vez de adivinhar um reshape.
#
# Isto e um limite do que conseguimos OPERAR, e nao um julgamento sobre qual
# modelo e melhor -- a distincao importa e por isso a restricao vive separada da
# tolerancia. Alargar `SERVING_SCORE_TOLERANCE` para produzir o mesmo resultado
# seria um hardcode disfarcado de politica: esconderia atras de um numero de
# qualidade uma decisao que e de engenharia, e faria o relatorio afirmar que os
# modelos sao equivalentes quando nao sao.
#
# Com a restricao explicita, o relatorio consegue dizer as duas coisas: qual foi
# o melhor modelo da execucao e qual esta servindo. Implementada a inferencia
# sequencial, basta acrescentar SEQUENCE aqui e a decisao muda sozinha.
FAMILIAS_SERVIVEIS = (TABULAR,)

# Score de VALIDACAO CRUZADA, normalizado por unidade. Duas propriedades
# importam aqui:
#
# - Vem dos folds, nunca do teste: e isso que impede a selecao de contaminar o
#   numero que sera publicado.
# - E por unidade, nao a soma bruta. O score do C-MAPSS e um somatorio, entao
#   cresce com o tamanho do conjunto avaliado; folds tem tamanhos diferentes, e
#   comparar somas seria comparar tamanho de fold.
SCORE_COLUMN = "cv_cmapss_score_per_unit"


def modelos_serviveis(summary: pd.DataFrame) -> pd.DataFrame:
    """Subconjunto que a inferencia sabe operar hoje. Ver `FAMILIAS_SERVIVEIS`."""
    return summary[summary["family"].isin(FAMILIAS_SERVIVEIS)]


def select_serving_model(summary: pd.DataFrame) -> pd.Series:
    """Modelo a promover, a partir da tabela de resultados de uma execucao.

    Espera as colunas `model`, `family` e `cv_cmapss_score_per_unit`.

    A ordem dos passos e o que torna a decisao auditavel:

    1. Descartar o que a inferencia nao sabe servir (restricao de engenharia).
    2. Ordenar o que sobrou pelo score de validacao cruzada.
    3. Entre os praticamente empatados, o mais barato de operar.

    O passo 1 vem primeiro de proposito. Se viesse depois, um modelo servivel
    poderia ser descartado por estar fora da tolerancia em relacao a um modelo
    que nunca poderia ser promovido -- e a execucao terminaria sem candidato.
    """
    serviveis = modelos_serviveis(summary)
    if serviveis.empty:
        familias = sorted(summary["family"].unique())
        raise ValueError(
            f"Nenhum modelo servivel nesta execucao. Familias presentes: {familias}; "
            f"servíveis: {list(FAMILIAS_SERVIVEIS)}. Ou o treino rodou so com familias nao "
            f"servidas, ou a inferencia ganhou suporte novo e FAMILIAS_SERVIVEIS ficou para tras."
        )

    ranked = serviveis.sort_values(SCORE_COLUMN)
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

    Reporta a decisao em DUAS camadas, porque as duas perguntas sao diferentes:

    - `best_overall`: o melhor modelo da execucao, servivel ou nao. E a resposta
      honesta para "qual modelo teve o melhor resultado".
    - `promoted`: o que efetivamente vai servir.

    Quando os dois diferem, `excluded_by_constraint` diz se a causa foi a
    restricao operacional (o melhor nao e servivel) ou a troca por custo dentro
    da tolerancia. Sao motivos distintos, e um relatorio que os confunde faz o
    leitor achar que o modelo promovido e o melhor -- que e exatamente o tipo de
    afirmacao que este projeto evita.
    """
    promoted = select_serving_model(summary)
    best_overall = summary.sort_values(SCORE_COLUMN).iloc[0]
    melhor_servivel = modelos_serviveis(summary).sort_values(SCORE_COLUMN).iloc[0]

    def _gap(referencia) -> float:
        base = float(referencia[SCORE_COLUMN])
        return (float(promoted[SCORE_COLUMN]) - base) / base if base else 0.0

    excluido = best_overall["model"] != melhor_servivel["model"]

    return {
        "promoted": promoted,
        "best_overall": best_overall,
        "best_servable": melhor_servivel,
        # Mantido com o nome antigo: e a distancia ate o melhor da execucao.
        "best_by_score": best_overall,
        "gap_to_best": _gap(best_overall),
        "gap_to_best_servable": _gap(melhor_servivel),
        "excluded_by_constraint": bool(excluido),
        "traded_complexity": promoted["model"] != melhor_servivel["model"],
        "tolerance": SERVING_SCORE_TOLERANCE,
        "servable_families": list(FAMILIAS_SERVIVEIS),
    }
