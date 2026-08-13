"""Relatorio versionado do agrupamento de modos de falha.

O veredito e **gerado**, nao escrito: se a silhueta cair abaixo do nulo ou a
particao ficar instavel, o relatorio precisa dizer isso em vez de repetir uma
conclusao favoravel escrita a mao em outro dia. E o unico jeito de o artefato
continuar confiavel quando os dados ou os parametros mudarem.
"""
import pandas as pd

from engineering.common.config import REPO_ROOT
from engineering.common.logging_utils import get_logger
from engineering.ml.anomaly import HEALTHY_RUL_MIN
from engineering.ml.fault_modes import (
    EOL_WINDOW,
    N_BOOTSTRAP,
    N_DOCUMENTED_FAULT_MODES,
    N_NULL_DRAWS,
    SUBSAMPLE_FRACTION,
    ClusteringResult,
)
from engineering.ml.reporting import RESULTS_DIR, generated_at, git_revision, pct, ptbr, write

logger = get_logger(__name__)

REPORT_PATH = RESULTS_DIR / "fault-mode-clustering.md"
CSV_PATH = RESULTS_DIR / "fault-mode-clustering-assignments.csv"
TOP_DRIVERS = 6


def _verdict(r: ClusteringResult) -> str:
    """Conclusao derivada dos tres testes, nao pre-escrita."""
    if r.beats_null and r.is_stable:
        return (
            f"**Os {N_DOCUMENTED_FAULT_MODES} grupos se sustentam.** A silhueta observada "
            f"({ptbr(r.silhouette, 3)}) supera o percentil 95 do nulo de nuvem unica "
            f"({ptbr(r.null_silhouette_p95, 3)}), e a particao e estavel sob subamostragem "
            f"(ARI medio {ptbr(r.stability_ari, 3)}). A leitura defensavel e que a assinatura "
            f"de degradacao **e consistente com os {N_DOCUMENTED_FAULT_MODES} modos de falha "
            "documentados do FD004** -- e nao que cada unidade foi classificada corretamente, "
            "afirmacao que exigiria um rotulo que o dataset nao entrega."
        )
    if r.beats_null and not r.is_stable:
        return (
            f"**Separacao real, atribuicao fragil.** A silhueta ({ptbr(r.silhouette, 3)}) supera o "
            f"nulo ({ptbr(r.null_silhouette_p95, 3)}), entao ha estrutura de grupos no dado. Mas a "
            f"particao muda sob subamostragem (ARI {ptbr(r.stability_ari, 3)}, abaixo de 0,750): as "
            "unidades na fronteira trocam de lado. Serve para descrever *que existem dois padroes de "
            "degradacao*, nao para carimbar um modo em cada motor."
        )
    if not r.beats_null and r.is_stable:
        return (
            f"**Particao estavel, mas indistinguivel de nenhuma estrutura.** O ARI "
            f"({ptbr(r.stability_ari, 3)}) e alto, so que a silhueta observada "
            f"({ptbr(r.silhouette, 3)}) nao supera o percentil 95 do nulo "
            f"({ptbr(r.null_silhouette_p95, 3)}). Estabilidade sozinha nao prova nada: o k-means corta "
            "uma nuvem unica sempre no mesmo lugar. **Nao ha evidencia de dois modos** nesta "
            "assinatura."
        )
    return (
        f"**Sem evidencia de dois modos nesta assinatura.** A silhueta ({ptbr(r.silhouette, 3)}) fica "
        f"dentro do que uma nuvem unica produziria ({ptbr(r.null_silhouette_p95, 3)} no percentil 95) "
        f"e a particao e instavel (ARI {ptbr(r.stability_ari, 3)}). Isso **nao** refuta os dois modos "
        "documentados -- refuta que *esta* assinatura os separe. O caminho seria mudar a assinatura "
        "(trajetoria completa em vez do desvio de fim de vida), nao insistir no agrupamento."
    )


def _silhouette_table(r: ClusteringResult) -> str:
    lines = ["| k | Silhueta |", "|---:|---:|"]
    for k, s in r.silhouette_by_k.items():
        mark = " ← melhor" if k == r.best_k else ""
        doc = " (documentado)" if k == N_DOCUMENTED_FAULT_MODES else ""
        lines.append(f"| {k}{doc} | {ptbr(s, 3)}{mark} |")
    return "\n".join(lines)


def _k_reading(r: ClusteringResult) -> str:
    """Le a tabela de silhueta por k -- inclusive quando ela nao prefere o k documentado."""
    doc_sil = r.silhouette_by_k[N_DOCUMENTED_FAULT_MODES]
    if r.best_k == N_DOCUMENTED_FAULT_MODES:
        return (
            f"O k nao e escolhido por esta tabela: ele vem da documentacao do dataset "
            f"({N_DOCUMENTED_FAULT_MODES} modos). Que a silhueta tambem prefira "
            f"k={N_DOCUMENTED_FAULT_MODES} e confirmacao independente, nao o criterio."
        )

    best_sil = r.silhouette_by_k[r.best_k]
    lines = [
        f"**A silhueta prefere k={r.best_k} ({ptbr(best_sil, 3)}) ao k documentado "
        f"({ptbr(doc_sil, 3)}).** Isso precisa ser dito, nao contornado — o k aqui vem da "
        f"documentacao do dataset, e nao da tabela, entao a tabela e livre para discordar.",
        "",
        "A pergunta certa nao e qual k tem a maior silhueta, e sim se o k maior **contradiz** ou "
        f"**subdivide** os {N_DOCUMENTED_FAULT_MODES} modos.",
    ]

    if r.nesting_purity is None:
        return "\n".join(lines)

    if r.nesting_purity >= 0.90:
        lines += [
            "",
            f"Ele subdivide: cada grupo do k={r.best_k} cai em um unico grupo do "
            f"k={N_DOCUMENTED_FAULT_MODES} com pureza minima de {pct(r.nesting_purity)}. A particao "
            f"mais fina esta **aninhada** na mais grossa, o que e o comportamento esperado quando um "
            "dos modos tem sub-padroes (severidade, ritmo de degradacao) — e nao um terceiro modo "
            f"competindo com os {N_DOCUMENTED_FAULT_MODES} documentados.",
        ]
    else:
        lines += [
            "",
            f"Ele **atravessa** a particao de {N_DOCUMENTED_FAULT_MODES}: a pureza minima de "
            f"aninhamento e {pct(r.nesting_purity)}, ou seja os grupos do k={r.best_k} misturam "
            f"unidades dos dois grupos do k={N_DOCUMENTED_FAULT_MODES}. Isso enfraquece a leitura de "
            "dois modos nesta assinatura e merece investigacao antes de qualquer afirmacao sobre "
            "modo de falha.",
        ]
    return "\n".join(lines)


def _drivers_table(r: ClusteringResult) -> str:
    top = r.drivers.head(TOP_DRIVERS)
    centroid_cols = [c for c in top.columns if c.startswith("centroide_")]
    header = ["Sensor"] + [c.replace("centroide_c", "Cluster ") for c in centroid_cols] + ["Separacao"]
    lines = ["| " + " | ".join(header) + " |", "|---|" + "---:|" * (len(header) - 1)]
    for _, row in top.iterrows():
        cells = [f"`{row['sensor']}`"] + [ptbr(row[c], 3) for c in centroid_cols] + [ptbr(row["separacao"], 3)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _cluster_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c.startswith("c")]


def _regime_table(r: ClusteringResult) -> str:
    df = r.regime_confound
    cluster_cols = _cluster_columns(df)
    header = ["Regime operacional"] + [f"Cluster {c[1:]}" for c in cluster_cols]
    lines = ["| " + " | ".join(header) + " |", "|---|" + "---:|" * len(cluster_cols)]
    for _, row in df.iterrows():
        cells = [f"`{row['operating_regime']}`"] + [pct(row[c]) for c in cluster_cols]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _confound_reading(r: ClusteringResult) -> str:
    """Le a tabela de regime: os clusters sao modo de falha ou regime disfarcado?"""
    df = r.regime_confound
    cluster_cols = _cluster_columns(df)
    if len(cluster_cols) < 2 or df.empty:
        return ""
    # Maior diferenca de exposicao a um mesmo regime entre dois clusters.
    spread = float((df[cluster_cols].max(axis=1) - df[cluster_cols].min(axis=1)).max())
    if spread < 0.05:
        return (
            f"Os grupos voaram praticamente as mesmas condicoes: a maior diferenca de exposicao a um "
            f"mesmo regime e de {pct(spread)}. E o resultado desejado — os grupos **nao** sao regime "
            "disfarcado, e a normalizacao por regime feita no dbt cumpriu o papel dela."
        )
    return (
        f"**Atencao:** a exposicao a um mesmo regime difere em ate {pct(spread)} entre os grupos. Isso "
        "levanta a suspeita de que a particao esteja capturando condicao operacional em vez de modo de "
        "falha, e o resultado nao deve ser lido como recuperacao dos modos documentados sem investigar."
    )


def build_report(r: ClusteringResult, ctx: dict) -> str:
    return f"""# Resultados — agrupamento de modos de falha (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/fault_modes_report.py. Nao editar a mao:
     rode `make cluster-fault-modes` para atualizar. A narrativa (por que nao ha
     classificacao supervisionada, como a assinatura e construida e o que o
     resultado permite afirmar) fica em docs/phase3-anomaly.md. -->

## O limite, antes dos numeros

O FD004 e documentado com **{N_DOCUMENTED_FAULT_MODES} modos de falha**, mas o
rotulo **nao existe nos arquivos**. Nao ha verdade de referencia para treinar
nem para medir acuracia — entao aqui nao se classifica modo de falha, se
**agrupa assinatura de degradacao** e se testa se o agrupamento sobrevive a
validacao sem rotulo.

## Veredito

{_verdict(r)}

## Os tres testes

| Teste | Valor | Referencia |
|---|---:|---|
| Silhueta (k={N_DOCUMENTED_FAULT_MODES}) | {ptbr(r.silhouette, 3)} | {ctx["null_reference"]} |
| Estabilidade (ARI medio) | {ptbr(r.stability_ari, 3)} | >= 0,750 para particao confiavel |
| Tamanhos dos grupos | {ctx["cluster_sizes"]} | grupo degenerado indicaria corte arbitrario |

### Silhueta por k

{_silhouette_table(r)}

{_k_reading(r)}

## Quais sensores separam os grupos

Esta e a parte que da sentido fisico ao resultado. HPC e Fan sao componentes
distintos da turbina e afetam sensores distintos, entao os grupos precisam
divergir em **quais** sensores dominam o desvio — nao apenas na intensidade dele.

{_drivers_table(r)}

Os valores sao componentes do vetor de assinatura **normalizado**, ou seja
direcao de desvio, nao magnitude. Sinais opostos entre os grupos no mesmo
sensor sao o achado mais forte possivel aqui: significam que os dois modos
empurram aquela leitura em direcoes contrarias.

## Contra-teste: os grupos sao regime disfarcado?

Fracao media dos ciclos de cada unidade passados em cada condicao operacional,
por grupo. A comparacao e feita sobre a exposicao e nao sobre o "regime
dominante" de cada motor: no FD004 toda unidade passa pelos 6 regimes, entao o
regime dominante e quase o mesmo rotulo para a frota inteira — um contra-teste
que nunca acusaria nada.

{_regime_table(r)}

{_confound_reading(r)}

## Vida util por grupo

| Cluster | Unidades | Vida media (ciclos) |
|---|---:|---:|
{ctx["run_length_rows"]}

Grupos com vidas medias muito diferentes sugerem que os modos degradam em
ritmos distintos — informacao operacional util, e um sinal a mais de que a
particao nao e arbitraria.

## Contexto da execucao

| | |
|---|---|
| Gerado em | {ctx["generated_at"]} |
| Commit | `{ctx["git_revision"]}` |
| Unidades agrupadas | {ctx["n_units"]} (split `train`, que roda ate a falha) |
| Unidades descartadas | {ctx["n_discarded"]} (sem regiao saudavel observavel) |
| Sensores na assinatura | {len(r.features)} (z-score por regime) |
| Janela de fim de vida | ultimos {EOL_WINDOW} ciclos |
| Linha de base saudavel | RUL > {HEALTHY_RUL_MIN} |
| Reamostragens (estabilidade) | {N_BOOTSTRAP} a {pct(SUBSAMPLE_FRACTION, 0)} das unidades |
| Sorteios do nulo | {N_NULL_DRAWS} |

A atribuicao por unidade esta em
[`{CSV_PATH.name}`]({CSV_PATH.name}) — util para cruzar com o erro do modelo de
RUL e verificar se um dos modos e sistematicamente mais dificil de prever.
"""


def write_fault_modes_report(r: ClusteringResult, train: pd.DataFrame):
    sizes = ", ".join(f"c{c}={n}" for c, n in r.cluster_sizes.items())
    run_length_rows = "\n".join(
        f"| {c} | {r.cluster_sizes[c]} | {ptbr(r.run_length_by_cluster[c], 0)} |"
        for c in r.cluster_sizes.index
    )

    ctx = {
        "generated_at": generated_at(),
        "git_revision": git_revision(),
        "n_units": len(r.labels),
        "n_discarded": int(train["unit_number"].nunique() - len(r.labels)),
        "cluster_sizes": sizes,
        "run_length_rows": run_length_rows,
        "null_reference": (
            f"nulo de nuvem unica: media {ptbr(r.null_silhouette_mean, 3)}, "
            f"p95 {ptbr(r.null_silhouette_p95, 3)}"
        ),
    }

    path = write(REPORT_PATH, build_report(r, ctx))
    r.labels.rename("fault_mode_cluster").to_frame().to_csv(CSV_PATH)
    logger.info("Relatorio gravado em %s", path.relative_to(REPO_ROOT).as_posix())
    return path
