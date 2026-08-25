"""Camada de inferencia: pontua a frota EM OPERACAO e grava o resultado para o dbt.

Este modulo nao decide nada sobre modelo, deteccao ou agrupamento -- so aplica
o que `train.py`, `anomaly.py` e `fault_modes.py` ja definiram, sobre um
publico diferente do que aquelas analises usam.

## Quem e pontuado, e por que so eles

Apenas as unidades do split `test` (`data.test`, `data.test_source`). As
series de teste do C-MAPSS sao truncadas em um ponto arbitrario -- elas
representam motores AINDA EM OPERACAO, cujo RUL verdadeiro nao e observavel
(e o proprio motivo de o RUL_FD004.txt existir como arquivo separado). As
unidades de `train` rodaram ate a falha: sao historico consumido para ajustar
modelo, detector e agrupamento, nao frota a monitorar. Pontua-las produziria
uma tabela de "saude do ativo" cheia de motores que ja nao existem.

## Tres previsoes por ativo, cada uma sobre uma pergunta diferente

1. **RUL previsto** -- carregado do MLflow Model Registry (o modelo que
   `train.py` promoveu). Junto com a previsao, gravamos NOME e VERSAO do
   modelo: uma previsao sem essa proveniencia nao e auditavel -- ninguem
   consegue responder "qual modelo gerou este numero" um mes depois.

2. **Alarme de anomalia** -- ajustado uma unica vez sobre toda a base
   saudavel de treino disponivel (diferente da avaliacao em `anomaly.py`, que
   usa GroupKFold para medir antecedencia sem vazamento; aqui nao ha "unidade
   de avaliacao" a proteger, o objetivo e o melhor detector possivel em
   producao).

3. **Modo de falha** -- o k-means de `fault_modes.py` e ajustado nas
   assinaturas de TREINO (a hipotese dos 2 modos documentados so foi validada
   ali) e as unidades de teste sao atribuidas ao cluster mais proximo. A
   armadilha: uma unidade truncada cedo pode nao ter degradado ainda, e nesse
   caso a assinatura dela e so ruido normalizado -- a direcao nao significa
   nada e o cluster atribuido e arbitrario. Por isso gravamos tambem
   `fault_mode_deviation`, a norma do desvio ANTES de normalizar: e o sinal de
   quanto confiar na atribuicao de cluster daquela linha.

Uso:
    python -m engineering.ml.score
    python -m engineering.ml.score --no-write
"""

import argparse
import os

import numpy as np
import pandas as pd

from engineering.common.db import write_table
from engineering.common.logging_utils import get_logger
from engineering.ml import train
from engineering.ml.anomaly import HEALTHY_RUL_MIN, AlarmRule, IsolationForestDetector, first_alarm_position, smooth
from engineering.ml.dataset import UNCAPPED_TARGET, RulDataset, build_dataset, z_score_columns
from engineering.ml.fault_modes import EOL_WINDOW, N_DOCUMENTED_FAULT_MODES, build_signatures

logger = get_logger(__name__)

SCORES_SCHEMA = "ml"
SCORES_TABLE = "asset_scores"

# Mesmo teto que o treino aplica ao alvo (ADR 0006: degradacao nao observavel
# antes disso). Literal, e nao "y_train.max()" como em train.py, porque aqui
# nao ha um y_train por perto -- e o mesmo numero, so chegando por um caminho
# mais curto.
RUL_CLIP_MIN = 0.0
RUL_CLIP_MAX = 125.0

RANDOM_STATE = 42

# Ordem final da tabela de saida. Nao afeta o banco (write_table cria a tabela
# a partir das colunas do DataFrame de qualquer jeito), mas casa a leitura do
# codigo com o contrato documentado.
_OUTPUT_COLUMNS = [
    "asset_id",
    "unit_number",
    "scored_at_cycle",
    "predicted_rul",
    "rul_model_name",
    "rul_model_version",
    "anomaly_score",
    "anomaly_threshold",
    "anomaly_alarm",
    "anomaly_alarm_cycle",
    "cycles_since_alarm",
    "fault_mode_cluster",
    "fault_mode_deviation",
]

# Colunas que ficam nulas quando a unidade nao alarmou ou nao tem regiao
# saudavel observavel. Precisam ser inteiro ANULAVEL (pandas "Int64", nao o
# int64 comum) -- do contrario write_table._sqlalchemy_type_for_series ve um
# dtype "object" (int misturado com None) e grava a coluna como texto no
# banco, quebrando o contrato de tipo silenciosamente.
_NULLABLE_INT_COLUMNS = ["anomaly_alarm_cycle", "cycles_since_alarm", "fault_mode_cluster"]


def load_rul_model() -> tuple[object, str, str]:
    """Carrega o modelo de RUL promovido no MLflow Model Registry, com proveniencia.

    mlflow fica importado aqui dentro, nao no topo do modulo: e uma dependencia
    pesada e opcional (extra "ml" do pyproject), e carrega-la so quando de fato
    vai pontuar evita o custo -- e a dependencia -- em qualquer coisa que so
    importe este arquivo, incluindo os testes, que nunca chamam esta funcao de
    verdade (ela e substituida por um modelo falso via monkeypatch).
    """
    import mlflow

    tracking_uri = os.environ.get("MLFLOW_TRACKING_URI", train.DEFAULT_TRACKING_URI)
    mlflow.set_tracking_uri(tracking_uri)

    # A versao e resolvida ANTES do load. Invertido, o load falha primeiro e
    # com um traceback de dentro do MLflow ("Registered Model ... not found"),
    # que nao diz a coisa util: qual store foi consultado. O modo de falha mais
    # provavel aqui nao e "o modelo nao existe", e "esta apontando para o store
    # errado" -- e o erro precisa dizer isso.
    #
    # search_model_versions e nao get_latest_versions: esta ultima esta
    # deprecada desde o MLflow 2.9 (pertence ao mecanismo de "stages", que sai
    # em uma major futura) e ja emite FutureWarning. Como o registry aqui nao
    # usa stages, ordenar por numero de versao da a mesma resposta.
    client = mlflow.MlflowClient()
    try:
        versions = client.search_model_versions(f"name='{train.REGISTERED_MODEL_NAME}'")
    except Exception as exc:
        raise RuntimeError(_registry_unreachable_message(tracking_uri)) from exc
    if not versions:
        raise RuntimeError(_registry_unreachable_message(tracking_uri))

    latest = max(versions, key=lambda v: int(v.version))
    model = mlflow.pyfunc.load_model(f"models:/{train.REGISTERED_MODEL_NAME}/{latest.version}")
    logger.info("Modelo carregado: %s v%s (tracking: %s)", latest.name, latest.version, tracking_uri)
    return model, latest.name, str(latest.version)


def _registry_unreachable_message(tracking_uri: str) -> str:
    return (
        f"Nenhuma versao de '{train.REGISTERED_MODEL_NAME}' encontrada no MLflow Model Registry "
        f"em {tracking_uri}.\n"
        "Causas provaveis:\n"
        "  - o treino ainda nao rodou neste ambiente (`make train-rul`);\n"
        "  - o store do MLflow nao e o mesmo do treino. O padrao e um SQLite na raiz do repo, "
        "que NAO e compartilhado com o container do Airflow -- e os artefatos ficam gravados com "
        "caminho absoluto da maquina que treinou, entao nem montar o arquivo resolve. Para rodar "
        "o scoring fora da maquina de treino, aponte MLFLOW_TRACKING_URI para um servidor de "
        "tracking comum. Ver docs/phase4-serving.md."
    )


def _score_rul(data: RulDataset) -> pd.DataFrame:
    """RUL previsto por unidade de teste, com a proveniencia do modelo.

    O modelo promovido e sempre tabular (uma linha por ativo). Se um dia um
    modelo sequencial for promovido, `model.predict(data.X_test)` recebe um
    2-D e falha com o erro de shape do proprio estimador -- de proposito: e
    melhor a inferencia quebrar alto e claro do que adivinhar em silencio um
    reshape que pode estar errado.
    """
    model, model_name, model_version = load_rul_model()

    predicted = np.clip(np.asarray(model.predict(data.X_test), dtype=float), RUL_CLIP_MIN, RUL_CLIP_MAX)

    return pd.DataFrame(
        {
            "unit_number": data.test["unit_number"].to_numpy(),
            "predicted_rul": predicted,
            "rul_model_name": model_name,
            "rul_model_version": model_version,
        }
    )


def _fit_anomaly_detector(train_df: pd.DataFrame, features: list[str], rule: AlarmRule):
    """Ajusta o detector e o limiar UMA vez sobre toda a base saudavel de treino.

    Diferente de `anomaly.evaluate_detector`: aquele usa GroupKFold para nao
    deixar o limiar ver a unidade em que e avaliado, porque o objetivo e medir
    antecedencia sem vazamento. Aqui nao ha "unidade de avaliacao" a proteger
    -- o objetivo e o melhor detector possivel para producao, entao ele ve
    toda a base saudavel disponivel.
    """
    healthy = train_df[train_df[UNCAPPED_TARGET] > HEALTHY_RUL_MIN]
    detector = IsolationForestDetector().fit(healthy[features].to_numpy())
    threshold = float(np.quantile(detector.score(healthy[features].to_numpy()), rule.quantile))
    return detector, threshold


def _score_anomaly(data: RulDataset, features: list[str], rule: AlarmRule | None = None) -> pd.DataFrame:
    """Alarme de anomalia por unidade de teste, sobre o historico completo dela.

    Usa `test_source` (todos os ciclos observados), nao `data.test` (so o
    ultimo): a regra de persistencia de `first_alarm_position` precisa da
    serie inteira para saber se o desvio e sustentado ou so um pico isolado.
    """
    rule = rule or AlarmRule()
    detector, threshold = _fit_anomaly_detector(data.train, features, rule)

    rows = []
    ordered = data.test_source.sort_values(["unit_number", "time_in_cycles"])
    for unit, unit_df in ordered.groupby("unit_number", sort=False):
        scores = detector.score(unit_df[features].to_numpy())
        smoothed = smooth(scores, rule.ewma_alpha)
        pos = first_alarm_position(smoothed, threshold, rule.persistence)

        cycles = unit_df["time_in_cycles"].to_numpy()
        alarm_cycle = int(cycles[pos]) if pos is not None else None
        rows.append(
            {
                "unit_number": unit,
                "anomaly_score": float(smoothed[-1]),
                "anomaly_threshold": threshold,
                "anomaly_alarm": pos is not None,
                "anomaly_alarm_cycle": alarm_cycle,
                "cycles_since_alarm": int(cycles[-1] - alarm_cycle) if pos is not None else None,
            }
        )
    return pd.DataFrame(rows)


def _test_unit_signatures(test_source: pd.DataFrame, features: list[str]) -> tuple[pd.DataFrame, pd.Series]:
    """Assinatura de desvio por unidade de teste, com a norma pre-normalizacao preservada.

    Mesma conta de `fault_modes.build_signatures`, mas essa versao devolve
    tambem a norma que aquela descarta de proposito (o objetivo dela e so
    direcao). Aqui a norma carrega um segundo significado que a analise de
    treino nao precisa: uma unidade de teste truncada cedo pode ainda estar na
    regiao saudavel, e nesse caso a "direcao" do desvio e ruido normalizado --
    a atribuicao de cluster feita em cima dela nao quer dizer nada. Norma baixa
    e o sinal de que a unidade ainda nao degradou e a atribuicao e pouco
    confiavel (ver `fault_mode_deviation` no contrato de saida).

    Unidades sem regiao saudavel observavel (nunca ficaram acima do teto) nao
    entram nem na direcao nem na norma -- sem linha de base propria nenhuma das
    duas tem significado.
    """
    directions: dict[int, np.ndarray] = {}
    norms: dict[int, float] = {}
    for unit, unit_df in test_source.sort_values("time_in_cycles").groupby("unit_number"):
        healthy = unit_df[unit_df[UNCAPPED_TARGET] > HEALTHY_RUL_MIN]
        if healthy.empty:
            continue
        eol = unit_df.tail(EOL_WINDOW)
        delta = eol[features].mean().to_numpy() - healthy[features].mean().to_numpy()
        norm = float(np.linalg.norm(delta))
        norms[unit] = norm
        # Norma zero e degenerado (nunca visto em dado real) e deixa a direcao
        # indefinida -- fica de fora do cluster, mas a norma (0.0) e registrada.
        if norm > 0:
            directions[unit] = delta / norm

    direction_df = pd.DataFrame.from_dict(directions, orient="index", columns=features)
    direction_df.index.name = "unit_number"
    return direction_df, pd.Series(norms, name="fault_mode_deviation")


def _score_fault_mode(data: RulDataset, features: list[str]) -> pd.DataFrame:
    """Cluster de modo de falha e a norma de confianca da atribuicao, por unidade de teste."""
    from sklearn.cluster import KMeans

    train_signatures = build_signatures(data.train, features)
    model = KMeans(n_clusters=N_DOCUMENTED_FAULT_MODES, n_init=50, random_state=RANDOM_STATE).fit(
        train_signatures.to_numpy()
    )

    directions, deviations = _test_unit_signatures(data.test_source, features)
    clusters = (
        pd.Series(model.predict(directions.to_numpy()), index=directions.index)
        if not directions.empty
        else pd.Series(dtype="int64")
    )

    unit_numbers = data.test["unit_number"]
    return pd.DataFrame(
        {
            "unit_number": unit_numbers.to_numpy(),
            "fault_mode_cluster": unit_numbers.map(clusters).to_numpy(),
            "fault_mode_deviation": unit_numbers.map(deviations).to_numpy(),
        }
    )


def score_fleet(data: RulDataset | None = None) -> pd.DataFrame:
    """Monta a tabela de saude do ativo sem tocar no banco -- e o que os testes exercitam."""
    data = data or build_dataset()
    features = z_score_columns(data.feature_columns)

    base = data.test[["asset_id", "unit_number", "time_in_cycles"]].rename(
        columns={"time_in_cycles": "scored_at_cycle"}
    )

    result = (
        base.merge(_score_rul(data), on="unit_number", how="left")
        .merge(_score_anomaly(data, features), on="unit_number", how="left")
        .merge(_score_fault_mode(data, features), on="unit_number", how="left")
    )
    for col in _NULLABLE_INT_COLUMNS:
        result[col] = result[col].astype("Int64")

    logger.info(
        "Frota pontuada: %d unidades | %d alarmes de anomalia | %d sem cluster de modo de falha atribuido",
        len(result),
        int(result["anomaly_alarm"].sum()),
        int(result["fault_mode_cluster"].isna().sum()),
    )
    return result[_OUTPUT_COLUMNS]


def run(write_to_db: bool = True, data: RulDataset | None = None) -> pd.DataFrame:
    scores = score_fleet(data)
    if write_to_db:
        write_table(scores, table=SCORES_TABLE, schema=SCORES_SCHEMA)
    return scores


def main() -> None:
    parser = argparse.ArgumentParser(description="Pontua a frota em operacao do C-MAPSS FD004.")
    parser.add_argument("--no-write", action="store_true", help=f"Nao gravar em {SCORES_SCHEMA}.{SCORES_TABLE}.")
    args = parser.parse_args()
    run(write_to_db=not args.no_write)


if __name__ == "__main__":
    main()
