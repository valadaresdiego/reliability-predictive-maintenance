"""Montagem de janelas deslizantes por unidade, para os modelos sequenciais.

Os modelos tabulares tratam cada ciclo como uma linha independente e recebem a
tendencia ja mastigada nas features moveis (`*_roll_mean`, `*_roll_std`)
calculadas no dbt. Um LSTM nao precisa disso: ele recebe a serie bruta e
aprende a estrutura temporal sozinho -- por isso alimenta-lo com as features
derivadas seria redundante, e o input aqui e so o z-score por regime de cada
sensor.

O contrato de avaliacao e o mesmo dos modelos tabulares (ultimo ciclo de cada
unidade de teste), o que mantem as metricas comparaveis entre as duas
familias.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from engineering.common.logging_utils import get_logger
from engineering.ml.dataset import TARGET, UNCAPPED_TARGET, RulDataset, z_score_columns

logger = get_logger(__name__)

# Comprimento da janela em ciclos. 30 e o valor consolidado na literatura do
# C-MAPSS: longo o bastante para conter tendencia de degradacao, curto o
# bastante para nao descartar as unidades de teste mais curtas.
SEQUENCE_LENGTH = 30


@dataclass
class SequenceDataset:
    """Janelas (n, timesteps, n_features) alinhadas com alvo e grupo."""

    X_train: np.ndarray
    y_train: np.ndarray
    groups_train: np.ndarray
    X_test: np.ndarray
    y_test: np.ndarray
    y_test_capped: np.ndarray
    feature_columns: list[str]


def sequence_feature_columns(all_features: list[str]) -> list[str]:
    """So os z-scores por regime: as features moveis sao derivaveis da janela."""
    return z_score_columns(all_features)


def _pad_or_trim(window: np.ndarray, length: int) -> np.ndarray:
    """Deixa a janela com exatamente `length` passos.

    Unidades mais curtas que a janela sao preenchidas a ESQUERDA repetindo o
    primeiro ciclo observado. Zero-padding seria pior: zero e um valor valido
    de z-score (a media do regime), entao o modelo leria o preenchimento como
    "sensor em condicao nominal" em vez de "sem dado". Repetir a primeira
    leitura mantem a janela dentro da distribuicao e preserva a forma da
    tendencia no trecho real.
    """
    n = len(window)
    if n >= length:
        return window[-length:]
    pad = np.repeat(window[:1], length - n, axis=0)
    return np.concatenate([pad, window], axis=0)


def _unit_windows(
    unit_df: pd.DataFrame, features: list[str], length: int, target: str
) -> tuple[list[np.ndarray], list[float]]:
    """Uma janela terminando em cada ciclo da unidade (stride 1)."""
    values = unit_df[features].to_numpy(dtype=np.float32)
    targets = unit_df[target].to_numpy(dtype=np.float32)

    windows, labels = [], []
    for end in range(len(unit_df)):
        windows.append(_pad_or_trim(values[: end + 1], length))
        labels.append(targets[end])
    return windows, labels


def build_sequence_dataset(data: RulDataset, length: int = SEQUENCE_LENGTH) -> SequenceDataset:
    """Converte o RulDataset tabular em janelas.

    Treino: uma janela por ciclo de cada unidade (stride 1), o que aproveita
    toda a serie em vez de so o ponto final.

    Teste: uma unica janela por unidade, terminando no ultimo ciclo observado
    -- exatamente o ponto que o protocolo do C-MAPSS avalia, e o mesmo que os
    modelos tabulares recebem.
    """
    features = sequence_feature_columns(data.feature_columns)

    train_sorted = data.train.sort_values(["unit_number", "time_in_cycles"])
    X_list, y_list, group_list = [], [], []
    for unit, unit_df in train_sorted.groupby("unit_number", sort=False):
        windows, labels = _unit_windows(unit_df, features, length, TARGET)
        X_list.extend(windows)
        y_list.extend(labels)
        group_list.extend([unit] * len(windows))

    # O conjunto de teste do RulDataset ja e so o ultimo ciclo de cada unidade,
    # mas a janela precisa dos ciclos ANTERIORES -- que estao no dataframe
    # completo, nao no recorte. Por isso o test_source separado.
    test_source = data.test_source[data.test_source["unit_number"].isin(data.test["unit_number"])].sort_values(
        ["unit_number", "time_in_cycles"]
    )

    X_test, y_test, y_test_capped = [], [], []
    for _, unit_df in test_source.groupby("unit_number", sort=False):
        values = unit_df[features].to_numpy(dtype=np.float32)
        X_test.append(_pad_or_trim(values, length))
        y_test.append(float(unit_df[UNCAPPED_TARGET].iloc[-1]))
        y_test_capped.append(float(unit_df[TARGET].iloc[-1]))

    ds = SequenceDataset(
        X_train=np.stack(X_list),
        y_train=np.asarray(y_list, dtype=np.float32),
        groups_train=np.asarray(group_list),
        X_test=np.stack(X_test),
        y_test=np.asarray(y_test, dtype=np.float32),
        y_test_capped=np.asarray(y_test_capped, dtype=np.float32),
        feature_columns=features,
    )
    logger.info(
        "Sequencias montadas: treino %s | teste %s | janela %d | %d features",
        ds.X_train.shape,
        ds.X_test.shape,
        length,
        len(features),
    )
    return ds
