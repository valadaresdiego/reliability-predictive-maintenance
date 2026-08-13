"""Deteccao de anomalia por desvio de uma linha de base saudavel.

O modelo de RUL responde *quanto* falta. Este modulo responde uma pergunta
diferente e complementar: *este motor esta se comportando fora do normal agora?*
-- sem depender de uma previsao numerica de vida restante.

Por que isso e viavel aqui e nao seria em qualquer dataset: o mart de features
ja entrega z-score **por regime operacional**. Sem essa normalizacao, qualquer
detector dispararia a cada troca de condicao de voo, confundindo "mudou o
regime" com "o motor esta degradando" -- que e o erro classico do FD004.

## De onde vem o rotulo

**Nao** do evento `anomaly_detected` de `maintenance_logs`. Aquele campo e
`run_length - random(20, 40)` (ver engineering/synthetic/generators/
lifecycle.py) -- um sorteio ancorado no ponto de falha, sem nenhuma relacao com
os sensores. Treinar ou avaliar contra ele ensinaria o modelo a adivinhar um
offset aleatorio, e ainda violaria a fronteira do ADR 0005 entre telemetria
real e historico sintetico.

O rotulo usado aqui vem da estrutura do proprio dataset: as unidades de treino
rodam **ate a falha**, entao o RUL de cada ciclo e conhecido. Isso da uma
particao defensavel:

- `rul > 125`  -> **saudavel**. E o mesmo limiar do teto de RUL (ADR 0006), pela
  mesma razao: cedo demais na vida a degradacao nao e observavel nos sensores.
- `rul <= 30`  -> **degradado**. Perto o suficiente da falha para o sinal existir.
- entre os dois -> **ambiguo**, descartado da avaliacao. Nao ha como afirmar em
  que ciclo exato a degradacao comeca, e fingir que ha inflaria ou afundaria a
  metrica dependendo de onde a linha fosse posta.

E importante ser explicito sobre o que isso **nao** e: nao e um rotulo de
anomalia independente, e uma reescrita do RUL. Ele mede se o detector encontra
o mesmo fim de vida que ja conhecemos -- o valor esta em faze-lo **sem** prever
RUL, com um modelo ajustado so no que e saudavel.

## Protocolo

`GroupKFold` por unidade: a linha de base e o limiar sao ajustados nas unidades
de treino do fold, e as metricas saem das unidades que ficaram de fora. O
limiar nunca ve a unidade em que e avaliado -- calibra-lo no conjunto de
avaliacao seria vazamento e produziria uma taxa de falso alarme ficticia.

Uso:
    python -m engineering.ml.anomaly
    python -m engineering.ml.anomaly --detector mahalanobis
"""
import argparse
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

from engineering.common.logging_utils import get_logger
from engineering.ml.dataset import UNCAPPED_TARGET, build_dataset, z_score_columns

logger = get_logger(__name__)

# Fronteiras da particao saudavel/degradado, em ciclos de RUL. Ver o docstring
# do modulo: 125 e o mesmo teto do ADR 0006 (degradacao nao observavel antes),
# e a faixa entre os dois e descartada por ser genuinamente ambigua.
HEALTHY_RUL_MIN = 125
DEGRADED_RUL_MAX = 30

N_SPLITS = 5
RANDOM_STATE = 42

# Fracao maxima de unidades que podem receber um alarme ainda saudaveis para o
# detector ser considerado utilizavel. Nao e uma metrica a otimizar, e uma
# restricao: acima disso a equipe deixa de olhar para o alarme, e o detector
# vale zero por melhor que seja o AUC.
FALSE_ALARM_BUDGET = 0.10


@dataclass(frozen=True)
class AlarmRule:
    """Transforma o score continuo em uma decisao de alarme.

    Os tres parametros existem porque um score bruto acima do limiar nao e
    motivo para abrir uma ordem de manutencao: ruido de sensor produz picos
    isolados o tempo todo. Degradacao real e *persistente*.
    """

    # Suavizacao exponencial: da peso ao historico recente sem exigir uma
    # janela fixa, e e o que separa tendencia de pico isolado.
    ewma_alpha: float = 0.15
    # Ciclos consecutivos acima do limiar antes de alarmar. Sobe a barra para
    # o falso alarme ao custo de alguns ciclos de atraso na deteccao.
    persistence: int = 5
    # Quantil da distribuicao de scores saudaveis (das unidades de ajuste) que
    # define o limiar. 0.99 = tolerar 1% de ciclos saudaveis acima dele antes
    # da regra de persistencia entrar.
    quantile: float = 0.99


# ---------------------------------------------------------------------------
# Detectores. Todos seguem o mesmo contrato: fit(X_saudavel) -> score(X) alto
# quando a linha esta longe do que foi visto como saudavel.
# ---------------------------------------------------------------------------


class MeanAbsZ:
    """Piso de comparacao: media do |z-score| entre sensores. Nao ajusta nada.

    Cumpre o papel do `baseline_mean` do modelo de RUL. Se um detector treinado
    nao superar isto, o custo de manter o detector nao se justifica -- o desvio
    ja esta na escala certa graças a normalizacao por regime feita no dbt.
    """

    def fit(self, X: np.ndarray) -> "MeanAbsZ":
        return self

    def score(self, X: np.ndarray) -> np.ndarray:
        return np.mean(np.abs(X), axis=1)


class Mahalanobis:
    """Distancia ao centro da nuvem saudavel, corrigida pela covariancia dela.

    A diferenca para o |z| medio e que os sensores do C-MAPSS sao fortemente
    correlacionados entre si. Um desvio de 2 sigma em dois sensores que sempre
    andam juntos e normal; o mesmo desvio em dois que costumam andar em
    direcoes opostas nao e. So a covariancia enxerga essa distincao.

    Ledoit-Wolf em vez da covariancia amostral: com 16 sensores colineares a
    matriz fica mal condicionada, e a inversa amplifica direcoes de variancia
    quase nula ate o score virar ruido.
    """

    def __init__(self) -> None:
        self._mean: np.ndarray | None = None
        self._precision: np.ndarray | None = None

    def fit(self, X: np.ndarray) -> "Mahalanobis":
        from sklearn.covariance import LedoitWolf

        lw = LedoitWolf().fit(X)
        self._mean, self._precision = lw.location_, lw.precision_
        return self

    def score(self, X: np.ndarray) -> np.ndarray:
        d = X - self._mean
        return np.einsum("ij,jk,ik->i", d, self._precision, d)


class PcaResidual:
    """Erro de reconstrucao de uma PCA ajustada so no saudavel.

    A intuicao: em condicao nominal os 16 sensores vivem num subespaco de
    poucas dimensoes (eles medem o mesmo motor). A PCA aprende esse subespaco.
    Degradacao empurra a leitura para *fora* dele, e o residuo cresce -- mesmo
    quando nenhum sensor isolado saiu da sua faixa normal.

    E a versao linear e barata do autoencoder que a literatura usa. Vale mais
    aqui do que uma rede: 16 features e um subespaco quase linear nao dao a uma
    rede o que explorar.
    """

    def __init__(self, variance_kept: float = 0.90) -> None:
        self.variance_kept = variance_kept
        self._pca = None

    def fit(self, X: np.ndarray) -> "PcaResidual":
        from sklearn.decomposition import PCA

        self._pca = PCA(n_components=self.variance_kept, random_state=RANDOM_STATE).fit(X)
        return self

    def score(self, X: np.ndarray) -> np.ndarray:
        reconstructed = self._pca.inverse_transform(self._pca.transform(X))
        return np.sum((X - reconstructed) ** 2, axis=1)


class IsolationForestDetector:
    """Isolation Forest: nao assume forma nenhuma para a nuvem saudavel.

    Mahalanobis e PCA presumem estrutura elipsoidal/linear. Este entra como
    contraponto nao-parametrico -- se ganhar por larga margem, a nuvem saudavel
    nao e elipsoidal e as premissas dos outros dois estao erradas.
    """

    def __init__(self) -> None:
        self._model = None

    def fit(self, X: np.ndarray) -> "IsolationForestDetector":
        from sklearn.ensemble import IsolationForest

        self._model = IsolationForest(
            n_estimators=200, contamination="auto", random_state=RANDOM_STATE, n_jobs=-1
        ).fit(X)
        return self

    def score(self, X: np.ndarray) -> np.ndarray:
        # score_samples e mais alto para o mais normal; invertido para manter o
        # contrato "maior = mais anomalo" comum a todos os detectores.
        return -self._model.score_samples(X)


def build_detectors() -> dict[str, object]:
    return {
        "mean_abs_z": MeanAbsZ(),
        "mahalanobis": Mahalanobis(),
        "pca_residual": PcaResidual(),
        "isolation_forest": IsolationForestDetector(),
    }


# ---------------------------------------------------------------------------
# Regra de alarme e avaliacao
# ---------------------------------------------------------------------------


def smooth(scores: np.ndarray, alpha: float) -> np.ndarray:
    """EWMA causal: cada ponto so ve o proprio passado."""
    return pd.Series(scores).ewm(alpha=alpha, adjust=False).mean().to_numpy()


def first_alarm_position(smoothed: np.ndarray, threshold: float, persistence: int) -> int | None:
    """Indice do primeiro ciclo que fecha `persistence` ciclos consecutivos acima do limiar.

    Devolve o indice do ULTIMO ciclo da sequencia -- e nele que o alarme
    dispararia em producao, porque so ali a persistencia esta confirmada.
    Creditar o primeiro ciclo da sequencia inflaria o tempo de antecedencia com
    ciclos que o operador ainda nao teria visto.
    """
    above = smoothed > threshold
    if len(above) < persistence:
        return None
    # Soma movel de `persistence` posicoes; == persistence significa todos True.
    run = np.convolve(above.astype(int), np.ones(persistence, dtype=int), mode="valid")
    hits = np.flatnonzero(run == persistence)
    return int(hits[0] + persistence - 1) if hits.size else None


def _unit_outcome(unit_df: pd.DataFrame, scores: np.ndarray, threshold: float, rule: AlarmRule) -> dict:
    """Resultado do alarme para uma unidade: dispara? quando? com quanta antecedencia?"""
    rul = unit_df[UNCAPPED_TARGET].to_numpy()
    pos = first_alarm_position(smooth(scores, rule.ewma_alpha), threshold, rule.persistence)

    if pos is None:
        return {"alarmed": False, "false_alarm": False, "lead_time": np.nan}

    rul_at_alarm = float(rul[pos])
    return {
        "alarmed": True,
        # Alarme disparado enquanto a unidade ainda estava na regiao saudavel:
        # nao ha degradacao a detectar ali, entao e falso por construcao.
        "false_alarm": rul_at_alarm > HEALTHY_RUL_MIN,
        # Ciclos de antecedencia: quanto tempo a equipe teria para agir.
        "lead_time": rul_at_alarm,
    }


def _fold_metrics(
    detector, fit_df: pd.DataFrame, eval_df: pd.DataFrame, features: list[str], rule: AlarmRule
) -> dict[str, float]:
    from sklearn.metrics import roc_auc_score

    healthy_fit = fit_df[fit_df[UNCAPPED_TARGET] > HEALTHY_RUL_MIN]
    fitted = detector.fit(healthy_fit[features].to_numpy())

    # Limiar calibrado SO no que o detector viu como saudavel no proprio fold.
    threshold = float(np.quantile(fitted.score(healthy_fit[features].to_numpy()), rule.quantile))

    eval_scores = fitted.score(eval_df[features].to_numpy())

    # Metrica sem limiar: compara os detectores independentemente da regra de
    # alarme, que tem parametros arbitrarios. A faixa ambigua fica de fora.
    rul = eval_df[UNCAPPED_TARGET].to_numpy()
    labeled = (rul > HEALTHY_RUL_MIN) | (rul <= DEGRADED_RUL_MAX)
    auc = float(roc_auc_score((rul[labeled] <= DEGRADED_RUL_MAX).astype(int), eval_scores[labeled]))

    # Alinhado pelo indice do dataframe, nao por posicao: a regra de alarme le
    # a serie de cada unidade em ordem cronologica, e um desalinhamento aqui
    # nao levantaria erro -- so produziria uma metrica errada em silencio.
    scored = eval_df.assign(_score=eval_scores)
    outcomes = [
        _unit_outcome(unit_df, unit_df["_score"].to_numpy(), threshold, rule)
        for _, unit_df in scored.groupby("unit_number", sort=False)
    ]

    alarmed = np.array([o["alarmed"] for o in outcomes])
    false_alarm = np.array([o["false_alarm"] for o in outcomes])
    lead = np.array([o["lead_time"] for o in outcomes], dtype=float)
    # Antecedencia so faz sentido nos alarmes verdadeiros: um falso alarme na
    # regiao saudavel produziria um "lead time" enorme e enganoso.
    true_lead = lead[alarmed & ~false_alarm]

    return {
        "auc": auc,
        # Uma unidade que alarmou em falso NAO conta como detectada, mesmo que
        # fosse alarmar de novo depois: em producao o que a equipe atende e o
        # PRIMEIRO alarme, e se ele foi em falso a deteccao seguinte chega
        # depois de a confianca no painel ja ter sido gasta.
        "detection_rate": float(np.mean(alarmed & ~false_alarm)),
        "false_alarm_rate": float(np.mean(false_alarm)),
        "median_lead_time": float(np.median(true_lead)) if true_lead.size else float("nan"),
        "mean_lead_time": float(np.mean(true_lead)) if true_lead.size else float("nan"),
    }


def evaluate_detector(
    name: str, detector, train: pd.DataFrame, features: list[str], rule: AlarmRule
) -> dict[str, float]:
    logger.info("Avaliando detector %s...", name)
    ordered = train.sort_values(["unit_number", "time_in_cycles"])
    groups = ordered["unit_number"].to_numpy()

    folds = []
    for fold, (fit_idx, eval_idx) in enumerate(
        GroupKFold(n_splits=N_SPLITS).split(ordered, groups=groups), 1
    ):
        m = _fold_metrics(detector, ordered.iloc[fit_idx], ordered.iloc[eval_idx], features, rule)
        folds.append(m)
        logger.info(
            "  fold %d/%d: auc=%.3f | deteccao=%.0f%% | falso alarme=%.0f%% | antecedencia=%.0f ciclos",
            fold,
            N_SPLITS,
            m["auc"],
            m["detection_rate"] * 100,
            m["false_alarm_rate"] * 100,
            m["median_lead_time"],
        )

    return {"detector": name, **{k: float(np.mean([f[k] for f in folds])) for k in folds[0]}}


def select_best(summary: pd.DataFrame, max_false_alarm_rate: float = FALSE_ALARM_BUDGET) -> pd.Series:
    """Maior antecedencia entre os que respeitam o orcamento de falso alarme.

    Ordenar por AUC responderia a pergunta errada. O que decide se um detector
    entra em producao e o par (quanto aviso ele da, quantas vezes ele mente):
    um detector que avisa 80 ciclos antes mas dispara em metade da frota
    saudavel e ignorado pela operacao em uma semana, e a partir dai vale zero.

    Por isso o orcamento de falso alarme e uma restricao, nao um termo de
    soma -- e so entre quem passa por ela que a antecedencia decide.
    """
    eligible = summary[summary["false_alarm_rate"] <= max_false_alarm_rate]
    if eligible.empty:
        logger.warning(
            "Nenhum detector respeita o orcamento de %.0f%% de falso alarme; caindo para o menor.",
            max_false_alarm_rate * 100,
        )
        return summary.sort_values("false_alarm_rate").iloc[0]
    return eligible.sort_values("median_lead_time", ascending=False).iloc[0]


def run(
    detectors_to_run: list[str] | None = None,
    rule: AlarmRule | None = None,
    write_results_report: bool | None = None,
    data=None,
) -> pd.DataFrame:
    rule = rule or AlarmRule()
    specs = build_detectors()
    is_full_run = not detectors_to_run
    if detectors_to_run:
        unknown = set(detectors_to_run) - set(specs)
        if unknown:
            raise ValueError(f"Detector(es) desconhecido(s): {sorted(unknown)}. Opcoes: {list(specs)}")
        specs = {k: v for k, v in specs.items() if k in detectors_to_run}

    if write_results_report is None:
        write_results_report = is_full_run

    data = data or build_dataset()
    features = z_score_columns(data.feature_columns)
    # So unidades de treino: sao as unicas que rodam ate a falha, e sem o fim
    # da vida observado nao ha como medir antecedencia de deteccao.
    train = data.train

    summary = pd.DataFrame(
        [evaluate_detector(name, det, train, features, rule) for name, det in specs.items()]
    ).sort_values("auc", ascending=False)

    logger.info("\n%s", summary.to_string(index=False))

    if write_results_report:
        from engineering.ml.anomaly_report import write_anomaly_report

        write_anomaly_report(summary, train, features, rule)

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Avalia detectores de anomalia sobre o C-MAPSS FD004.")
    parser.add_argument("--detector", action="append", dest="detectors", help="Detector (repetivel).")
    parser.add_argument("--no-report", action="store_true", help="Nao regravar docs/ml-results/.")
    args = parser.parse_args()
    run(detectors_to_run=args.detectors, write_results_report=False if args.no_report else None)


if __name__ == "__main__":
    main()
