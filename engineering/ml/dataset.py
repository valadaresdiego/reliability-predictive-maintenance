"""Carga do mart de features e montagem dos conjuntos de treino e teste.

A camada de features vive em dbt (mart_ml_features_cmapss). Este modulo nao
calcula feature nenhuma -- so le a tabela e monta os splits. Manter a
engenharia de features fora daqui e o que garante que treino e inferencia
enxerguem exatamente as mesmas colunas.
"""

from dataclasses import dataclass

import pandas as pd

from engineering.common.db import read_table
from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)

FEATURES_SCHEMA = "staging_marts"
FEATURES_TABLE = "mart_ml_features_cmapss"

# Colunas que identificam a linha ou sao alvo -- tudo o que sobra e feature.
_ID_COLUMNS = [
    "cycle_id",
    "unit_number",
    "dataset_split",
    "asset_id",
    "operating_regime",
    # Metadado de qualidade, nao feature: marca linhas normalizadas pela
    # estatistica global por operarem num regime ausente do treino.
    "is_unseen_regime",
]
_TARGET_COLUMNS = ["rul_raw", "rul_capped"]

# Alvo de treino (com teto) e alvo de avaliacao (verdadeiro). Ver RulDataset.y_test.
TARGET = "rul_capped"
UNCAPPED_TARGET = "rul_raw"


@dataclass
class RulDataset:
    """Treino (todas as linhas) e teste (ultimo ciclo de cada unidade)."""

    train: pd.DataFrame
    test: pd.DataFrame
    feature_columns: list[str]
    # Todos os ciclos das unidades de teste, nao so o ultimo. Os modelos
    # tabulares nao usam, mas os sequenciais precisam do historico anterior
    # para montar a janela que termina no ponto avaliado.
    test_source: pd.DataFrame

    @property
    def X_train(self) -> pd.DataFrame:
        return self.train[self.feature_columns]

    @property
    def y_train(self) -> pd.Series:
        return self.train[TARGET]

    @property
    def X_test(self) -> pd.DataFrame:
        return self.test[self.feature_columns]

    @property
    def y_test(self) -> pd.Series:
        """RUL VERDADEIRO do arquivo RUL_FD004, sem teto.

        O teto se aplica ao alvo de TREINO (a degradacao nao e observavel cedo
        demais, ver ADR 0006), mas avaliar contra o alvo capado seria enganoso:
        27% das unidades de teste tem RUL verdadeiro acima de 125, e comparar a
        previsao com 125 em vez do valor real transforma o erro dessas unidades
        em zero por construcao. Isso derrubaria o RMSE para um patamar melhor
        que o da literatura sem que o modelo fosse melhor.

        A convencao dominante no C-MAPSS (Heimes 2008 em diante) e exatamente
        esta: treinar com teto, avaliar contra o RUL verdadeiro.
        """
        return self.test[UNCAPPED_TARGET]

    @property
    def y_test_capped(self) -> pd.Series:
        """Alvo capado no teste, so como diagnostico do objetivo de treino."""
        return self.test[TARGET]

    @property
    def train_groups(self) -> pd.Series:
        """Unidade de cada linha de treino, para validacao cruzada agrupada."""
        return self.train["unit_number"]


def z_score_columns(all_features: list[str]) -> list[str]:
    """So os z-scores por regime, sem as features moveis derivadas deles.

    Usado por todo consumidor que ve a serie temporal em vez de uma linha
    isolada (janelas do LSTM, deteccao de anomalia, assinatura de modo de
    falha): para esses, `*_roll_mean`/`*_roll_std` sao redundantes -- derivam
    da propria janela que eles ja recebem.
    """
    return [c for c in all_features if c.endswith("_z")]


def load_features(engine=None) -> pd.DataFrame:
    """Le o mart de features via SQLAlchemy Core, NAO via pandas.read_sql().

    Nao e preferencia de estilo. O Airflow 2.9.x traz SQLAlchemy 1.4.x e quebra
    se for forcado para >=2.0, mas `pandas.read_sql()` exige >=2.0 para
    reconhecer a conexao (pandas.compat._optional.VERSIONS) -- com 1.4 ele cai
    no caminho de DBAPI cru e levanta "Query must be a string unless using
    sqlalchemy". O codigo funcionava localmente e falhava dentro do container.

    E a mesma regra que engineering/common/db.py segue desde a Fase 1, e o
    motivo esta comentado em airflow/requirements.txt.
    """
    df = read_table(FEATURES_TABLE, schema=FEATURES_SCHEMA, engine=engine)
    logger.info("Features carregadas: %d linhas, %d colunas", len(df), len(df.columns))
    return df


def build_dataset(features: pd.DataFrame | None = None) -> RulDataset:
    """Monta os conjuntos seguindo o protocolo de avaliacao do C-MAPSS.

    Treino: todas as linhas das unidades `train`, que rodam ate a falha.

    Teste: APENAS o ultimo ciclo de cada unidade `test`. Isso nao e uma
    amostragem por conveniencia -- e o protocolo do dataset. As series de teste
    sao truncadas em um ponto arbitrario e o arquivo RUL_FD004.txt da o RUL
    verdadeiro naquele ponto; e sobre ele que a literatura reporta resultados.
    Avaliar em todas as linhas de teste inflaria a amostra com ciclos iniciais,
    que sao faceis (RUL saturado no teto) e deixariam as metricas otimistas.
    """
    df = features if features is not None else load_features()

    feature_columns = [c for c in df.columns if c not in _ID_COLUMNS + _TARGET_COLUMNS]

    train = df[df["dataset_split"] == "train"].copy()

    test_all = df[df["dataset_split"] == "test"]
    last_cycle_idx = test_all.groupby("unit_number")["time_in_cycles"].idxmax()
    test = test_all.loc[last_cycle_idx].copy()

    logger.info(
        "Dataset montado: treino %d linhas (%d unidades) | teste %d unidades | %d features",
        len(train),
        train["unit_number"].nunique(),
        len(test),
        len(feature_columns),
    )
    return RulDataset(
        train=train,
        test=test,
        feature_columns=feature_columns,
        test_source=test_all.copy(),
    )
