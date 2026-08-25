"""Gera o relatorio versionado de resultados do treino de RUL.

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

from pathlib import Path

import pandas as pd

from engineering.common.config import REPO_ROOT
from engineering.common.logging_utils import get_logger
from engineering.ml.promotion import SCORE_COLUMN, promotion_rationale, select_serving_model
from engineering.ml.reporting import RESULTS_DIR, generated_at, git_revision, markdown_table
from engineering.ml.reporting import ptbr as _ptbr

logger = get_logger(__name__)

REPORT_PATH = RESULTS_DIR / "rul-model-results.md"
CSV_PATH = RESULTS_DIR / "rul-model-results.csv"

_COLUMN_LABELS = {
    "model": "Modelo",
    "family": "Familia",
    "cv_rmse": "CV RMSE",
    "test_rmse": "Test RMSE (verdadeiro)",
    "test_capped_rmse": "Test RMSE (capado)",
    "test_mae": "Test MAE",
    "cv_cmapss_score_per_unit": "Score C-MAPSS (CV, por unidade)",
    "test_cmapss_score": "Score C-MAPSS (teste)",
}
_TEXT_COLUMNS = {"model", "family"}


def _promotion_section(summary: pd.DataFrame) -> str:
    """Explica a promocao, incluindo quando ela NAO e o melhor numero absoluto.

    Escrito a partir de promotion.promotion_rationale() em vez de reimplementar
    a regra: se as duas logicas divergissem, o relatorio anunciaria um modelo
    diferente do que esta realmente registrado.
    """
    r = promotion_rationale(summary)
    promoted, melhor = r["promoted"], r["best_overall"]

    lines = [
        "### Modelo promovido",
        "",
        f"**`{promoted['model']}`**, registrado no MLflow Model Registry como `cmapss_rul_regressor`.",
        "",
    ]

    # A restricao operacional e a explicacao mais forte quando se aplica, entao
    # vem primeiro -- e nunca fica implicita: dizer so "promovido: catboost"
    # deixaria o leitor concluir que ele foi o melhor da execucao.
    if r["excluded_by_constraint"]:
        lines += [
            f"**O melhor resultado da execucao nao foi este.** Foi o `{melhor['model']}` "
            f"({melhor['family']}), com {_ptbr(melhor[SCORE_COLUMN], 1)} contra "
            f"{_ptbr(promoted[SCORE_COLUMN], 1)} por unidade na validacao cruzada -- uma diferenca de "
            f"{_ptbr(r['gap_to_best'] * 100, 1)}%, que e material e nao cabe em tolerancia nenhuma.",
            "",
            f"Ele nao foi promovido por uma **restricao de engenharia, nao de qualidade**: a inferencia "
            f"({'`engineering/ml/score.py`'}) pontua a frota a partir de uma linha por ativo, e um modelo "
            f"da familia `{melhor['family']}` precisa de uma janela de ciclos por unidade. Servi-lo exigiria "
            "manter historico recente por ativo no momento da predicao.",
            "",
            f"As familias servidas hoje sao {', '.join(f'`{f}`' for f in r['servable_families'])}. A "
            "restricao esta declarada em [promotion.py](../../engineering/ml/promotion.py) e o relatorio a "
            "reporta em vez de escondê-la atras de uma tolerancia alargada -- que produziria a mesma escolha "
            "afirmando algo falso, que os modelos seriam equivalentes.",
            "",
            "Implementada a inferencia sequencial, basta acrescentar a familia a lista e a decisao muda sozinha.",
        ]
        if not r["traded_complexity"]:
            return "\n".join(lines)
        lines += [""]

    if not r["traded_complexity"] and not r["excluded_by_constraint"]:
        return "\n".join(
            lines
            + [
                "Aqui o melhor score tambem e o mais barato de operar, entao a politica de promocao",
                "nao precisou arbitrar nada.",
            ]
        )

    servivel = r["best_servable"]
    return "\n".join(
        lines
        + [
            f"Entre os modelos servidos, o melhor score e do `{servivel['model']}` "
            f"({_ptbr(servivel[SCORE_COLUMN], 1)} contra {_ptbr(promoted[SCORE_COLUMN], 1)} por unidade), e "
            f"mesmo assim nao e ele o promovido. A diferenca e de "
            f"{_ptbr(r['gap_to_best_servable'] * 100, 1)}%, dentro da tolerancia de "
            f"{_ptbr(r['tolerance'] * 100, 0)}% -- os dois sao equivalentes na pratica, e entre equivalentes",
            "ganha o mais barato de operar. Ver [promotion.py](../../engineering/ml/promotion.py).",
        ]
    )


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
            f"Entre os dois, o criterio alinhado com o custo real da operacao aponta `{by_score['model']}`.",
            "",
            f"Se o objetivo fosse publicar um numero comparavel com a literatura, `{by_rmse['model']}`",
            "seria o escolhido: RMSE e a metrica que os trabalhos do C-MAPSS reportam.",
        ]
    else:
        lines += [
            f"Os dois criterios concordam em `{by_score['model']}`: ele tem tanto o menor erro medio",
            "quanto o menor custo assimetrico.",
        ]

    lines += ["", _promotion_section(summary)]

    if not baseline.empty and not learned.empty:
        b = baseline.iloc[0]
        # Compara o PROMOVIDO com o piso, e nao o de melhor score: e o modelo
        # promovido que vai para producao, entao e o ganho dele que interessa
        # ao leitor. Usar o melhor numero aqui anunciaria uma reducao de erro
        # que ninguem vai receber.
        best = select_serving_model(summary)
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
            verdict = "compensa o custo" if s["test_rmse"] < t["test_rmse"] else "**nao** compensa o custo"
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
                "e complica reprocessar um ativo isolado. E esse custo, e nao a metrica sozinha, que a",
                "politica de promocao arbitra abaixo.",
            ]

    return "\n".join(lines)


def build_report(summary: pd.DataFrame, ctx: dict) -> str:
    # Mesma funcao que train.select_best() chama, e nao uma reimplementacao da
    # regra. A tabela continua ordenada por RMSE, entao o promovido quase nunca
    # e a primeira linha -- e justamente essa divergencia que a secao de
    # recomendacao existe para explicar.
    best = select_serving_model(summary)["model"]
    return f"""# Resultados — modelo de RUL (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/report.py. Nao editar a mao: rode
     `make train-rul` para atualizar. A narrativa (metodologia, protocolo de
     avaliacao e limitacoes) fica em docs/phase3-ml.md. -->

{markdown_table(summary, _COLUMN_LABELS, _TEXT_COLUMNS)}

**Promovido no MLflow Model Registry como `cmapss_rul_regressor`:** `{best}`
(score do C-MAPSS ordena, custo de inferencia desempata -- ver "Modelo promovido" abaixo).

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
        "generated_at": generated_at(),
        "git_revision": git_revision(),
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
