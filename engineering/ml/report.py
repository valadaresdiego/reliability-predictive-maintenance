"""Gera o relatorio versionado de resultados do treino.

Motivo: o MLflow guarda tudo em mlflow.db e mlruns/, que sao gitignored --
banco e binarios nao pertencem ao repositorio. So que isso deixava os
resultados existindo unicamente na maquina de quem treinou, e a tabela de
metricas na documentacao era transcrita a mao, livre para divergir do que o
codigo realmente produz.

Este modulo fecha a lacuna: o treino grava um markdown versionavel com as
metricas e o contexto que as torna auditaveis (commit, dimensoes do dataset,
teto do alvo), mais um CSV para consumo programatico. A documentacao narrativa
passa a referenciar este arquivo em vez de repetir os numeros.
"""
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from engineering.common.config import REPO_ROOT
from engineering.common.logging_utils import get_logger

logger = get_logger(__name__)

REPORT_PATH = REPO_ROOT / "docs" / "ml-results" / "rul-model-results.md"
CSV_PATH = REPO_ROOT / "docs" / "ml-results" / "rul-model-results.csv"

_COLUMN_LABELS = {
    "model": "Modelo",
    "family": "Familia",
    "cv_rmse": "CV RMSE",
    "test_rmse": "Test RMSE (verdadeiro)",
    "test_capped_rmse": "Test RMSE (capado)",
    "test_mae": "Test MAE",
    "test_cmapss_score": "Score C-MAPSS",
}
_TEXT_COLUMNS = {"model", "family"}


def _ptbr(value: float, decimals: int = 2) -> str:
    """Formata no padrao pt-BR (milhar com ponto, decimal com virgula)."""
    return f"{value:,.{decimals}f}".translate(str.maketrans({",": ".", ".": ","}))


def _git_revision() -> str:
    """Commit em que os numeros foram produzidos. 'indisponivel' se git nao responder."""
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=REPO_ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return f"{sha} (com alteracoes nao commitadas)" if dirty else sha
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return "indisponivel"


def _markdown_table(summary: pd.DataFrame) -> str:
    cols = [c for c in _COLUMN_LABELS if c in summary.columns]
    lines = [
        "| " + " | ".join(_COLUMN_LABELS[c] for c in cols) + " |",
        "|" + "".join("---|" if c in _TEXT_COLUMNS else "---:|" for c in cols),
    ]
    for _, row in summary.iterrows():
        cells = [str(row[c]) if c in _TEXT_COLUMNS else _ptbr(row[c]) for c in cols]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _comparison_section(summary: pd.DataFrame) -> str:
    """Compara os modelos e recomenda um, a partir dos numeros da execucao.

    Gerado em vez de escrito a mao porque a conclusao pode mudar a cada
    treino -- em especial quando RMSE e score do C-MAPSS discordam, que e o
    caso interessante e o que decide a escolha.
    """
    by_rmse = summary.sort_values("test_rmse").iloc[0]
    by_score = summary.sort_values("test_cmapss_score").iloc[0]
    learned = summary[summary["model"] != "baseline_mean"]
    baseline = summary[summary["model"] == "baseline_mean"]

    lines = [
        "## Comparacao e recomendacao",
        "",
        f"- **Menor RMSE:** `{by_rmse['model']}` ({_ptbr(by_rmse['test_rmse'])})",
        f"- **Menor score C-MAPSS:** `{by_score['model']}` ({_ptbr(by_score['test_cmapss_score'])})",
        "",
    ]

    if by_rmse["model"] != by_score["model"]:
        lines += [
            "Os dois criterios **discordam**, e e por isso que a escolha nao e automatica.",
            f"O `{by_rmse['model']}` tem o menor erro medio, mas o `{by_score['model']}` erra mais barato:",
            "o score do C-MAPSS penaliza previsao atrasada mais que antecipada, porque prever",
            "tarde significa a turbina falhar antes de a equipe chegar (parada nao programada,",
            "perda de producao) enquanto prever cedo so antecipa uma intervencao ja planejada.",
            "",
            f"**Recomendacao para manutencao preditiva: `{by_score['model']}`** -- e o criterio alinhado",
            "com o custo real da operacao. E o mesmo que `select_best()` usa para promover o modelo",
            "no MLflow Model Registry.",
            "",
            f"Se o objetivo fosse publicar um numero comparavel com a literatura, `{by_rmse['model']}`",
            "seria o escolhido: RMSE e a metrica que os trabalhos do C-MAPSS reportam.",
        ]
    else:
        lines += [
            f"Os dois criterios concordam em `{by_score['model']}`, o que simplifica a decisao:",
            "ele tem tanto o menor erro medio quanto o menor custo assimetrico. E o promovido",
            "no MLflow Model Registry.",
        ]

    if not baseline.empty and not learned.empty:
        b = baseline.iloc[0]
        best = by_score
        lines += [
            "",
            f"Contra o `baseline_mean`, o `{best['model']}` reduz o RMSE de {_ptbr(b['test_rmse'])} para "
            f"{_ptbr(best['test_rmse'])} "
            f"({_ptbr((1 - best['test_rmse'] / b['test_rmse']) * 100, 0)}% menor) e o score de "
            f"{_ptbr(b['test_cmapss_score'], 0)} para {_ptbr(best['test_cmapss_score'], 0)} "
            f"({_ptbr(b['test_cmapss_score'] / best['test_cmapss_score'], 0)}x menor).",
        ]

    if "family" in summary.columns and summary["family"].nunique() > 1:
        seq = summary[summary["family"] == "sequence"].sort_values("test_rmse")
        tab = summary[(summary["family"] == "tabular") & (summary["model"] != "baseline_mean")]
        tab = tab.sort_values("test_rmse")
        if not seq.empty and not tab.empty:
            s, t = seq.iloc[0], tab.iloc[0]
            verdict = (
                "compensa o custo" if s["test_rmse"] < t["test_rmse"] else "**nao** compensa o custo"
            )
            lines += [
                "",
                "### Sequencial vs tabular",
                "",
                f"O melhor sequencial (`{s['model']}`, RMSE {_ptbr(s['test_rmse'])}) contra o melhor",
                f"tabular (`{t['model']}`, RMSE {_ptbr(t['test_rmse'])}): a arquitetura recorrente",
                f"{verdict} neste dataset.",
                "",
                "O lado operacional pesa na decisao tanto quanto a metrica. Os modelos tabulares",
                "treinam em segundos e recebem uma linha por vez -- basta o ultimo ciclo do ativo.",
                "O LSTM leva minutos por fold em CPU e exige uma janela de 30 ciclos por unidade na",
                "inferencia, o que obriga a manter historico recente disponivel no momento da predicao",
                "e complica reprocessar um ativo isolado. Se a diferenca de metrica for pequena, o",
                "custo de operar o sequencial pode nao se pagar.",
            ]

    return "\n".join(lines)


def build_report(summary: pd.DataFrame, ctx: dict) -> str:
    # Mesmo criterio de train.select_best(): score do C-MAPSS, nao RMSE. A
    # tabela continua ordenada por RMSE, entao o promovido nem sempre e a
    # primeira linha -- e justamente essa divergencia que a secao de
    # recomendacao explica.
    best = summary.sort_values("test_cmapss_score").iloc[0]["model"]
    return f"""# Resultados — modelo de RUL (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/report.py. Nao editar a mao: rode
     `make train-rul` para atualizar. A narrativa (metodologia, protocolo de
     avaliacao e limitacoes) fica em docs/phase3-ml.md. -->

{_markdown_table(summary)}

**Promovido no MLflow Model Registry como `cmapss_rul_regressor`:** `{best}`
(escolhido pelo score do C-MAPSS -- ver a recomendacao abaixo).

{_comparison_section(summary)}

## Como ler estes numeros

- **Test RMSE (verdadeiro)** e a metrica principal: calculada contra o RUL real
  do `RUL_FD004.txt`, sem teto. E a comparavel com a literatura (~22-30 para o
  FD004, o subset mais dificil dos quatro).
- **Test RMSE (capado)** e diagnostico do objetivo de treino, nao resultado.
  Fica sistematicamente melhor porque {_ptbr(ctx["pct_above_cap"], 0)}% das unidades de teste tem RUL
  real acima do teto de {_ptbr(ctx["rul_cap"], 0)} -- comparar a previsao com o teto zera o erro
  dessas unidades por construcao.
- **Score C-MAPSS** penaliza previsao atrasada mais que antecipada (prever tarde
  significa a turbina falhar antes de a manutencao chegar). E uma soma, entao
  cresce com o numero de unidades avaliadas.
- **CV RMSE** vem de `GroupKFold` por unidade sobre o treino, contra o alvo
  capado -- por isso nao e diretamente comparavel com as colunas de teste.

O `baseline_mean` preve sempre a media do treino. Existe para dar escala: sem
ele nao da para dizer se um RMSE de {_ptbr(summary.iloc[0]["test_rmse"], 0)} e bom.

## Contexto da execucao

| | |
|---|---|
| Gerado em | {ctx["generated_at"]} |
| Commit | `{ctx["git_revision"]}` |
| Linhas de treino | {_ptbr(ctx["n_train_rows"], 0)} |
| Unidades de treino | {ctx["n_train_units"]} |
| Unidades de teste | {ctx["n_test_units"]} |
| Features (tabular) | {ctx["n_features"]} |
| Features (sequencial) | {ctx["n_sequence_features"]} sensores x {ctx["sequence_length"]} ciclos |
| Alvo de treino | `rul_capped` (teto {_ptbr(ctx["rul_cap"], 0)}) |
| Alvo de avaliacao | `rul_raw` (verdadeiro, sem teto) |
| Validacao | GroupKFold({ctx["cv_splits"]}) por `unit_number` |
"""


def write_report(summary: pd.DataFrame, data, cv_splits: int) -> Path:
    """Grava o relatorio markdown e o CSV equivalente. Devolve o caminho do markdown."""
    from engineering.ml.dataset import TARGET, UNCAPPED_TARGET
    from engineering.ml.sequences import SEQUENCE_LENGTH, sequence_feature_columns

    rul_cap = float(data.train[TARGET].max())

    ctx = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "git_revision": _git_revision(),
        "n_train_rows": len(data.train),
        "n_train_units": int(data.train["unit_number"].nunique()),
        "n_test_units": len(data.test),
        "n_features": len(data.feature_columns),
        "n_sequence_features": len(sequence_feature_columns(data.feature_columns)),
        "sequence_length": SEQUENCE_LENGTH,
        "rul_cap": rul_cap,
        "pct_above_cap": float((data.test[UNCAPPED_TARGET] > rul_cap).mean() * 100),
        "cv_splits": cv_splits,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(build_report(summary, ctx), encoding="utf-8")
    summary.to_csv(CSV_PATH, index=False)

    logger.info("Relatorio gravado em %s", REPORT_PATH.relative_to(REPO_ROOT).as_posix())
    return REPORT_PATH
