"""Metricas de avaliacao de RUL: RMSE e a funcao de score assimetrica do C-MAPSS."""

import numpy as np

# Constantes da funcao de score definida por Saxena et al. no desafio PHM'08,
# usada como metrica padrao do C-MAPSS desde entao. Nao sao ajustaveis: sao o
# que torna o resultado comparavel com a literatura.
_EARLY_DECAY = 13.0
_LATE_DECAY = 10.0


def rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_true, y_pred = np.asarray(y_true, dtype=float), np.asarray(y_pred, dtype=float)
    return float(np.sqrt(np.mean((y_pred - y_true) ** 2)))


def cmapss_score(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Score assimetrico do C-MAPSS. Menor e melhor; 0 e a previsao perfeita.

    d = previsto - real.

    - d < 0 (previsao ANTECIPADA, o modelo acha que a falha vem antes do que
      vem): penalidade exp(-d/13) - 1.
    - d >= 0 (previsao ATRASADA, o modelo acha que ainda ha vida sobrando):
      penalidade exp(d/10) - 1.

    O decaimento menor no ramo atrasado faz a penalidade crescer mais rapido
    ali, e isso e deliberado: prever tarde demais significa a turbina falhar
    antes da manutencao chegar, enquanto prever cedo demais so antecipa uma
    intervencao. RMSE sozinho trata os dois erros como equivalentes, o que
    inverte a prioridade real de manutencao -- por isso as duas metricas sao
    sempre reportadas juntas.
    """
    y_true, y_pred = np.asarray(y_true, dtype=float), np.asarray(y_pred, dtype=float)
    d = y_pred - y_true
    penalties = np.where(d < 0, np.exp(-d / _EARLY_DECAY) - 1, np.exp(d / _LATE_DECAY) - 1)
    return float(np.sum(penalties))


def evaluate(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """RMSE, score do C-MAPSS e o score normalizado por unidade avaliada.

    O score bruto e uma SOMA, entao cresce com o numero de motores avaliados e
    nao pode ser comparado entre conjuntos de tamanhos diferentes -- dai o
    score_per_unit, que e o que permite comparar validacao e teste.
    """
    n = len(y_true)
    score = cmapss_score(y_true, y_pred)
    return {
        "rmse": rmse(y_true, y_pred),
        "cmapss_score": score,
        "cmapss_score_per_unit": score / n if n else float("nan"),
        "mae": float(np.mean(np.abs(np.asarray(y_pred, float) - np.asarray(y_true, float)))),
        "n": float(n),
    }
