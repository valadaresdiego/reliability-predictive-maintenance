"""Recuperacao nao-supervisionada dos modos de falha do FD004.

## A pergunta e o limite

O FD004 e documentado como tendo **dois modos de falha** (degradacao do HPC e
degradacao do Fan) alem das 6 condicoes operacionais. Mas o rotulo **nao esta
nos arquivos**: `raw.cmapss_cycles` tem `unit_number`, `time_in_cycles`, 3
`op_setting` e 21 `sensor`, e nada mais. Os dois modos sao uma propriedade de
*como a NASA gerou* a simulacao, nao um dado entregue.

Consequencia direta, e ela decide o desenho deste modulo: **classificacao
supervisionada de tipo de falha e impossivel** com os dados como estao. Nao ha
verdade de referencia nem para treinar nem para medir. Qualquer numero de
"acuracia de tipo de falha" publicado sobre o FD004 sem rotulo externo e
inventado.

O que se pode fazer com honestidade e agrupar as unidades pela **assinatura de
degradacao** e verificar se emergem dois grupos estaveis. A afirmacao
defensavel e *"recuperamos 2 grupos consistentes com os 2 modos documentados"*
-- nunca *"classificamos o modo de falha com X% de acuracia"*.

## Assinatura

Para cada unidade de treino (as unicas que rodam ate a falha):

    assinatura = media(z no fim da vida) - media(z na regiao saudavel)

O vetor resultante tem uma entrada por sensor e diz *em que direcao* a unidade
se afastou do proprio comportamento nominal. Ele e entao normalizado para
norma 1: a direcao e o que distingue **modo** de falha, enquanto o modulo
distingue **severidade**. Sem normalizar, o k-means separaria unidades que
degradaram muito das que degradaram pouco -- o que nao e a pergunta.

A subtracao da linha de base saudavel da propria unidade e o que remove o
efeito residual de regime e de variacao entre motores: o que sobra e a
mudanca, nao o nivel.

## Validacao sem rotulo

Sem verdade de referencia, "os clusters existem" precisa ser demonstrado em
vez de assumido -- o k-means devolve k grupos mesmo quando os dados sao uma
nuvem unica. Tres verificacoes independentes:

1. **Silhueta por k** -- se k=2 nao for competitivo, a estrutura de 2 modos
   nao esta no dado.
2. **Estabilidade** -- reagrupar em subamostras de unidades e comparar com o
   agrupamento de referencia (ARI). Particao instavel e artefato.
3. **Nulo parametrico** -- gerar dados de uma unica gaussiana com a mesma
   media e covariancia das assinaturas reais e agrupar do mesmo jeito. Se a
   silhueta real nao superar a distribuicao nula, k=2 nao diz nada: o k-means
   estaria so cortando uma nuvem ao meio.

E um contra-teste de confusao: se os grupos coincidirem com o regime
operacional dominante, eles nao sao modos de falha -- sao regime disfarcado.

Uso:
    python -m engineering.ml.fault_modes
"""
import argparse
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from engineering.common.logging_utils import get_logger
from engineering.ml.anomaly import HEALTHY_RUL_MIN
from engineering.ml.dataset import UNCAPPED_TARGET, build_dataset, z_score_columns

logger = get_logger(__name__)

# Numero de modos de falha documentado para o FD004. Fixo de proposito: e a
# hipotese que se testa, nao um hiperparametro a otimizar.
N_DOCUMENTED_FAULT_MODES = 2
# Ciclos finais que compoem a assinatura de fim de vida. Curto o bastante para
# o sinal de degradacao estar saturado, longo o bastante para media suavizar
# ruido de sensor.
EOL_WINDOW = 20
K_RANGE = range(2, 6)
N_BOOTSTRAP = 200
SUBSAMPLE_FRACTION = 0.8
N_NULL_DRAWS = 200
RANDOM_STATE = 42


@dataclass
class ClusteringResult:
    labels: pd.Series  # unit_number -> cluster
    signatures: pd.DataFrame  # unit_number x sensor, direcao normalizada
    silhouette_by_k: dict[int, float]
    silhouette: float
    stability_ari: float
    null_silhouette_mean: float
    null_silhouette_p95: float
    drivers: pd.DataFrame  # sensor, centroide por cluster, separacao
    regime_confound: pd.DataFrame
    cluster_sizes: pd.Series
    run_length_by_cluster: pd.Series
    best_k: int
    # Aninhamento da particao do melhor k na do k documentado. None quando o
    # melhor k e o documentado (nao ha o que aninhar).
    nesting_purity: float | None
    features: list[str] = field(default_factory=list)

    @property
    def beats_null(self) -> bool:
        """Silhueta real acima do percentil 95 do nulo de cluster unico."""
        return self.silhouette > self.null_silhouette_p95

    @property
    def is_stable(self) -> bool:
        """ARI medio >= 0.75 sob subamostragem. Abaixo disso a particao e fragil."""
        return self.stability_ari >= 0.75


def build_signatures(train: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    """Direcao normalizada do desvio de fim de vida, uma linha por unidade.

    Unidades sem regiao saudavel observavel (vida total <= o limiar) sao
    descartadas: sem linha de base propria, a subtracao nao tem significado e a
    assinatura mediria o nivel do motor em vez da mudanca dele.
    """
    rows = {}
    for unit, unit_df in train.sort_values("time_in_cycles").groupby("unit_number"):
        healthy = unit_df[unit_df[UNCAPPED_TARGET] > HEALTHY_RUL_MIN]
        if healthy.empty:
            continue
        eol = unit_df.tail(EOL_WINDOW)
        delta = eol[features].mean().to_numpy() - healthy[features].mean().to_numpy()
        norm = np.linalg.norm(delta)
        if norm == 0:
            continue
        rows[unit] = delta / norm

    signatures = pd.DataFrame.from_dict(rows, orient="index", columns=features)
    signatures.index.name = "unit_number"
    logger.info(
        "Assinaturas montadas: %d unidades de %d (%d sem regiao saudavel observavel)",
        len(signatures),
        train["unit_number"].nunique(),
        train["unit_number"].nunique() - len(signatures),
    )
    return signatures


def _fit_kmeans(X: np.ndarray, k: int, seed: int = RANDOM_STATE):
    from sklearn.cluster import KMeans

    # n_init alto porque o k-means e sensivel a inicializacao em dados
    # esfericos (que e exatamente o caso aqui: as assinaturas vivem na esfera
    # unitaria por construcao).
    return KMeans(n_clusters=k, n_init=50, random_state=seed).fit(X)


def _silhouette_by_k(X: np.ndarray) -> dict[int, float]:
    from sklearn.metrics import silhouette_score

    return {k: float(silhouette_score(X, _fit_kmeans(X, k).labels_)) for k in K_RANGE}


def _stability(X: np.ndarray, reference: np.ndarray, k: int) -> float:
    """ARI medio entre a particao de referencia e as de subamostras.

    Compara so as unidades presentes na subamostra: o ARI mede concordancia de
    particao, entao comparar em conjuntos diferentes nao teria sentido.
    """
    from sklearn.metrics import adjusted_rand_score

    rng = np.random.default_rng(RANDOM_STATE)
    n_sub = int(len(X) * SUBSAMPLE_FRACTION)
    scores = []
    for i in range(N_BOOTSTRAP):
        idx = rng.choice(len(X), size=n_sub, replace=False)
        sub_labels = _fit_kmeans(X[idx], k, seed=RANDOM_STATE + i).labels_
        scores.append(adjusted_rand_score(reference[idx], sub_labels))
    return float(np.mean(scores))


def _null_silhouette(X: np.ndarray, k: int) -> tuple[float, float]:
    """Silhueta esperada quando NAO ha estrutura de grupos.

    O nulo e uma unica gaussiana com a media e a covariancia das assinaturas
    reais, reprojetada na esfera unitaria para respeitar a mesma restricao
    geometrica. Isso isola o efeito de "o k-means sempre devolve k grupos" do
    efeito de haver grupos de verdade -- e a mesma ideia da estatistica de gap,
    com um nulo que preserva a correlacao entre sensores.
    """
    from sklearn.metrics import silhouette_score

    rng = np.random.default_rng(RANDOM_STATE)
    mean, cov = X.mean(axis=0), np.cov(X, rowvar=False)
    scores = []
    for _ in range(N_NULL_DRAWS):
        draw = rng.multivariate_normal(mean, cov, size=len(X))
        norms = np.linalg.norm(draw, axis=1, keepdims=True)
        draw = draw / np.where(norms == 0, 1.0, norms)
        scores.append(silhouette_score(draw, _fit_kmeans(draw, k).labels_))
    return float(np.mean(scores)), float(np.percentile(scores, 95))


def _drivers(signatures: pd.DataFrame, labels: np.ndarray) -> pd.DataFrame:
    """Sensores que mais separam os grupos.

    E a parte que da sentido fisico ao resultado: HPC e Fan sao componentes
    distintos da turbina e afetam sensores distintos. Se os grupos divergirem
    justamente em quais sensores dominam o desvio, isso e evidencia de que a
    particao encontrou modos de falha -- e nao um corte arbitrario.
    """
    centroids = signatures.groupby(labels).mean().T
    centroids.columns = [f"centroide_c{c}" for c in centroids.columns]
    # Amplitude entre centroides: para k=2 e o modulo da diferenca, e continua
    # valendo se um dia o k mudar.
    centroids["separacao"] = centroids.max(axis=1) - centroids.min(axis=1)
    return centroids.sort_values("separacao", ascending=False).reset_index(names="sensor")


def _regime_confound(train: pd.DataFrame, labels: pd.Series) -> pd.DataFrame:
    """Exposicao media a cada regime operacional, por cluster.

    Contra-teste: se os grupos refletirem em quais condicoes cada motor voou,
    eles nao sao modos de falha -- sao regime disfarcado. A normalizacao por
    regime feita no dbt deveria ter removido isso, e esta tabela e o que
    verifica se removeu mesmo.

    A comparacao e feita sobre a **fracao de ciclos de cada unidade em cada
    regime**, e nao sobre o regime dominante dela. No FD004 toda unidade passa
    pelos 6 regimes, entao "regime dominante" e praticamente o mesmo rotulo
    para a frota inteira -- um contra-teste que nunca acusaria nada.
    """
    exposure = (
        train.groupby(["unit_number", "operating_regime"]).size().unstack(fill_value=0).pipe(
            lambda df: df.div(df.sum(axis=1), axis=0)
        )
    )
    by_cluster = exposure.reindex(labels.index).groupby(labels).mean().T
    by_cluster.columns = [f"c{c}" for c in by_cluster.columns]
    return by_cluster.reset_index(names="operating_regime")


def _k_relationship(X: np.ndarray, reference: np.ndarray, best_k: int, k: int) -> float | None:
    """Quanto a particao de `best_k` esta ANINHADA na de `k`.

    Serve para a situacao em que a silhueta prefere um k diferente do
    documentado. Se cada grupo do k maior cair quase inteiro dentro de um grupo
    do k menor, o k maior esta **subdividindo** os modos (severidade, sub-modo)
    e nao contradizendo a hipotese de dois modos. Se os grupos atravessarem a
    particao de referencia, ai sim ha conflito.

    Devolve a menor fracao majoritaria entre os grupos do k maior: 1,0 significa
    aninhamento perfeito.
    """
    if best_k <= k:
        return None
    fine = _fit_kmeans(X, best_k).labels_
    purities = [
        pd.Series(reference[fine == c]).value_counts(normalize=True).iloc[0]
        for c in range(best_k)
        if (fine == c).any()
    ]
    return float(min(purities))


def cluster_fault_modes(train: pd.DataFrame, features: list[str], k: int = N_DOCUMENTED_FAULT_MODES):
    signatures = build_signatures(train, features)
    X = signatures.to_numpy()

    from sklearn.metrics import silhouette_score

    model = _fit_kmeans(X, k)
    labels = pd.Series(model.labels_, index=signatures.index, name="cluster")

    logger.info("Agrupando (k=%d) e validando sem rotulo...", k)
    sil_by_k = _silhouette_by_k(X)
    silhouette = float(silhouette_score(X, model.labels_))
    stability = _stability(X, model.labels_, k)
    null_mean, null_p95 = _null_silhouette(X, k)

    run_length = train.groupby("unit_number")["time_in_cycles"].max()
    best_k = max(sil_by_k, key=sil_by_k.get)

    result = ClusteringResult(
        labels=labels,
        signatures=signatures,
        silhouette_by_k=sil_by_k,
        silhouette=silhouette,
        stability_ari=stability,
        null_silhouette_mean=null_mean,
        null_silhouette_p95=null_p95,
        drivers=_drivers(signatures, model.labels_),
        regime_confound=_regime_confound(train, labels),
        cluster_sizes=labels.value_counts().sort_index(),
        run_length_by_cluster=run_length.reindex(labels.index).groupby(labels).mean(),
        best_k=best_k,
        nesting_purity=_k_relationship(X, model.labels_, best_k, k),
        features=features,
    )
    logger.info(
        "silhueta=%.3f | nulo p95=%.3f | estabilidade ARI=%.3f | tamanhos=%s",
        silhouette,
        null_p95,
        stability,
        result.cluster_sizes.to_dict(),
    )
    return result


def run(write_results_report: bool = True, data=None) -> ClusteringResult:
    data = data or build_dataset()
    features = z_score_columns(data.feature_columns)
    result = cluster_fault_modes(data.train, features)

    if write_results_report:
        from engineering.ml.fault_modes_report import write_fault_modes_report

        write_fault_modes_report(result, data.train)

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Agrupa modos de falha do C-MAPSS FD004.")
    parser.add_argument("--no-report", action="store_true", help="Nao regravar docs/ml-results/.")
    args = parser.parse_args()
    run(write_results_report=not args.no_report)


if __name__ == "__main__":
    main()
