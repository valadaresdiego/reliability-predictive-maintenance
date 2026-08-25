"""Primitivas compartilhadas pelos relatorios versionados de resultados.

Motivo de existirem: o MLflow guarda tudo em `mlflow.db` e `mlruns/`, que sao
gitignored -- banco e binarios nao pertencem ao repositorio. Sem um artefato
versionado, todo resultado existiria apenas na maquina de quem rodou, e as
tabelas na documentacao seriam transcritas a mao, livres para divergir do que o
codigo realmente produz.

Cada analise (RUL, deteccao de anomalia, modos de falha) tem seu proprio modulo
de relatorio, mas todas precisam das mesmas tres coisas: formatacao pt-BR, o
commit em que os numeros foram produzidos e uma tabela markdown.
"""

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from engineering.common.config import REPO_ROOT

RESULTS_DIR = REPO_ROOT / "docs" / "ml-results"


def ptbr(value: float, decimals: int = 2) -> str:
    """Formata no padrao pt-BR (milhar com ponto, decimal com virgula)."""
    return f"{value:,.{decimals}f}".translate(str.maketrans({",": ".", ".": ","}))


def pct(value: float, decimals: int = 1) -> str:
    """Fracao [0,1] como percentual pt-BR."""
    return f"{ptbr(value * 100, decimals)}%"


def git_revision() -> str:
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


def generated_at() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def markdown_table(
    df: pd.DataFrame,
    labels: dict[str, str],
    text_columns: set[str],
    formatters: dict[str, callable] | None = None,
) -> str:
    """Tabela markdown com colunas numericas alinhadas a direita.

    `labels` define quais colunas entram e em que ordem -- colunas ausentes do
    dataframe sao simplesmente ignoradas, para que um run parcial nao quebre.
    """
    formatters = formatters or {}
    cols = [c for c in labels if c in df.columns]
    lines = [
        "| " + " | ".join(labels[c] for c in cols) + " |",
        "|" + "".join("---|" if c in text_columns else "---:|" for c in cols),
    ]
    for _, row in df.iterrows():
        cells = [formatters.get(c, str if c in text_columns else ptbr)(row[c]) for c in cols]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path
