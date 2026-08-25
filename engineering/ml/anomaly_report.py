"""Relatorio versionado dos detectores de anomalia.

Mesmo racional de engineering/ml/report.py: sem artefato versionado, os
numeros existiriam so na maquina de quem rodou e a tabela na documentacao
seria transcrita a mao. A recomendacao tambem e gerada, e nao escrita, porque
ela depende de qual detector cabe no orcamento de falso alarme -- o que pode
mudar a cada execucao.
"""

import pandas as pd

from engineering.common.config import REPO_ROOT
from engineering.common.logging_utils import get_logger
from engineering.ml.anomaly import (
    DEGRADED_RUL_MAX,
    FALSE_ALARM_BUDGET,
    HEALTHY_RUL_MIN,
    N_SPLITS,
    AlarmRule,
    select_best,
)
from engineering.ml.reporting import (
    RESULTS_DIR,
    generated_at,
    git_revision,
    markdown_table,
    pct,
    ptbr,
    write,
)

logger = get_logger(__name__)

REPORT_PATH = RESULTS_DIR / "anomaly-detection-results.md"
CSV_PATH = RESULTS_DIR / "anomaly-detection-results.csv"

_COLUMN_LABELS = {
    "detector": "Detector",
    "auc": "AUC",
    "detection_rate": "Taxa de deteccao",
    "false_alarm_rate": "Falso alarme",
    "median_lead_time": "Antecedencia (mediana)",
    "mean_lead_time": "Antecedencia (media)",
}
_TEXT_COLUMNS = {"detector"}
_FORMATTERS = {
    "detector": lambda v: f"`{v}`",
    "auc": lambda v: ptbr(v, 3),
    "detection_rate": pct,
    "false_alarm_rate": pct,
    "median_lead_time": lambda v: f"{ptbr(v, 0)} ciclos",
    "mean_lead_time": lambda v: f"{ptbr(v, 0)} ciclos",
}


def _recommendation(summary: pd.DataFrame, rule: AlarmRule, budget: float) -> str:
    best = select_best(summary, max_false_alarm_rate=budget)
    by_auc = summary.sort_values("auc", ascending=False).iloc[0]
    baseline = summary[summary["detector"] == "mean_abs_z"]

    lines = [
        "## Recomendacao",
        "",
        f"**`{best['detector']}`** — avisa com **{ptbr(best['median_lead_time'], 0)} ciclos** de "
        f"antecedencia (mediana), detecta {pct(best['detection_rate'])} das unidades e dispara "
        f"em falso em {pct(best['false_alarm_rate'])} delas.",
        "",
    ]

    if best["detector"] != by_auc["detector"]:
        lines += [
            f"Note que o maior AUC e do `{by_auc['detector']}` ({ptbr(by_auc['auc'], 3)}), e ainda assim",
            "nao e ele o recomendado. AUC mede o ordenamento dos ciclos, nao o que a operacao sente:",
            "o que decide a entrada em producao e o par *quanto aviso da* × *quantas vezes mente*.",
            f"Um detector que dispara em mais de {pct(budget, 0)} da frota saudavel e ignorado pela",
            "equipe em uma semana, e a partir dai vale zero por melhor que seja o AUC.",
        ]
    else:
        lines += [
            f"Aqui os dois criterios concordam: `{best['detector']}` tem tanto o maior AUC quanto a",
            "maior antecedencia dentro do orcamento de falso alarme, o que simplifica a decisao.",
        ]

    if not baseline.empty:
        b = baseline.iloc[0]
        if b["detector"] == best["detector"]:
            lines += [
                "",
                "**Ressalva relevante:** o vencedor e o proprio piso de comparacao, que nao ajusta",
                "modelo nenhum. Isso diz que a normalizacao por regime feita no dbt ja resolve a maior",
                "parte do problema -- e que os detectores treinados nao estao pagando o proprio custo.",
            ]
        else:
            lines += [
                "",
                f"Contra o piso `mean_abs_z` (AUC {ptbr(b['auc'], 3)}, antecedencia "
                f"{ptbr(b['median_lead_time'], 0)} ciclos, falso alarme {pct(b['false_alarm_rate'])}), o",
                f"ganho do `{best['detector']}` e o que justifica manter um modelo ajustado em vez de",
                "uma regra de uma linha sobre os z-scores.",
            ]

    lines += [
        "",
        "### Como isso vira operacao",
        "",
        "O detector nao substitui o modelo de RUL: responde a outra pergunta. O RUL diz *quanto*",
        "falta e permite priorizar a fila de manutencao; o detector diz *que algo mudou agora*,",
        "sem depender de a previsao numerica estar calibrada. Na pratica os dois se cobrem --",
        "o alarme abre a inspecao, o RUL define a posicao dela na fila.",
        "",
        f"A regra de alarme em vigor: EWMA com alpha {ptbr(rule.ewma_alpha, 2)}, limiar no quantil",
        f"{ptbr(rule.quantile, 2)} da distribuicao saudavel e {rule.persistence} ciclos consecutivos",
        "acima dele. A persistencia e o que separa degradacao de ruido de sensor, ao custo de alguns",
        "ciclos de atraso -- e o mostrador certo para calibrar a tolerancia da operacao a falso alarme.",
    ]
    return "\n".join(lines)


def build_report(summary: pd.DataFrame, ctx: dict, rule: AlarmRule, budget: float) -> str:
    return f"""# Resultados — deteccao de anomalia (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/anomaly_report.py. Nao editar a mao:
     rode `make detect-anomalies` para atualizar. A narrativa (metodologia,
     origem do rotulo e limitacoes) fica em docs/phase3-anomaly.md. -->

{markdown_table(summary, _COLUMN_LABELS, _TEXT_COLUMNS, _FORMATTERS)}

{_recommendation(summary, rule, budget)}

## Como ler estes numeros

- **AUC** separa ciclos saudaveis (RUL > {HEALTHY_RUL_MIN}) de degradados (RUL <= {DEGRADED_RUL_MAX})
  pelo score bruto, **sem limiar**. E a metrica que compara os detectores
  independentemente da regra de alarme, cujos parametros sao escolhas
  operacionais. A faixa intermediaria fica de fora da conta: nao ha como
  afirmar em que ciclo exato a degradacao comeca.
- **Taxa de deteccao** e a fracao de unidades em que o alarme disparou de
  verdade (ja excluidos os falsos alarmes).
- **Falso alarme** e a fracao de unidades cujo primeiro alarme aconteceu ainda
  na regiao saudavel. E a metrica que mata um detector em producao: uma equipe
  que recebe alarme sem degradacao para de olhar para o painel.
- **Antecedencia** e o RUL no ciclo em que o alarme disparou — quantos ciclos
  a equipe teria para agir. E a metrica de negocio: e o que transforma
  manutencao corretiva em preditiva.
- O `mean_abs_z` nao ajusta modelo nenhum (so a media do |z| entre sensores).
  Existe para dar escala, como o `baseline_mean` no modelo de RUL.

## Contexto da execucao

| | |
|---|---|
| Gerado em | {ctx["generated_at"]} |
| Commit | `{ctx["git_revision"]}` |
| Unidades avaliadas | {ctx["n_units"]} (split `train`, que roda ate a falha) |
| Ciclos | {ptbr(ctx["n_cycles"], 0)} |
| Ciclos saudaveis (RUL > {HEALTHY_RUL_MIN}) | {ptbr(ctx["n_healthy"], 0)} |
| Ciclos degradados (RUL <= {DEGRADED_RUL_MAX}) | {ptbr(ctx["n_degraded"], 0)} |
| Ciclos ambiguos (descartados) | {ptbr(ctx["n_ambiguous"], 0)} |
| Sensores | {ctx["n_features"]} (z-score por regime) |
| Validacao | GroupKFold({ctx["cv_splits"]}) por `unit_number` |
| Orcamento de falso alarme | {pct(budget, 0)} das unidades |
"""


def write_anomaly_report(
    summary: pd.DataFrame,
    train: pd.DataFrame,
    features: list[str],
    rule: AlarmRule,
    budget: float = FALSE_ALARM_BUDGET,
):
    from engineering.ml.dataset import UNCAPPED_TARGET

    rul = train[UNCAPPED_TARGET]
    n_healthy = int((rul > HEALTHY_RUL_MIN).sum())
    n_degraded = int((rul <= DEGRADED_RUL_MAX).sum())

    ctx = {
        "generated_at": generated_at(),
        "git_revision": git_revision(),
        "n_units": int(train["unit_number"].nunique()),
        "n_cycles": len(train),
        "n_healthy": n_healthy,
        "n_degraded": n_degraded,
        "n_ambiguous": len(train) - n_healthy - n_degraded,
        "n_features": len(features),
        "cv_splits": N_SPLITS,
    }

    path = write(REPORT_PATH, build_report(summary, ctx, rule, budget))
    summary.to_csv(CSV_PATH, index=False)
    logger.info("Relatorio gravado em %s", path.relative_to(REPO_ROOT).as_posix())
    return path
