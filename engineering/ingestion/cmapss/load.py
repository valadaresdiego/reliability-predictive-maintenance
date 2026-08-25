"""Orquestra extract -> transform -> load para o C-MAPSS FD004.

Uso: python -m engineering.ingestion.cmapss.load [--raw-dir DIR]
"""

import argparse
from pathlib import Path

from engineering.common.config import CMAPSS_RAW_DIR
from engineering.common.db import write_table
from engineering.common.logging_utils import get_logger
from engineering.ingestion.cmapss.extract import read_cycles_file, read_rul_file
from engineering.ingestion.cmapss.transform import combine_cycles, enforce_dtypes

logger = get_logger(__name__)


def run(raw_dir: Path = CMAPSS_RAW_DIR) -> None:
    train = enforce_dtypes(read_cycles_file(raw_dir / "train_FD004.txt", "train"))
    test = enforce_dtypes(read_cycles_file(raw_dir / "test_FD004.txt", "test"))
    rul = read_rul_file(raw_dir / "RUL_FD004.txt")

    cycles = combine_cycles(train, test)

    write_table(cycles, "cmapss_cycles")
    write_table(rul, "cmapss_rul")

    logger.info(
        "Ingestão C-MAPSS concluída: %d ciclos (%d units train, %d units test), %d linhas RUL",
        len(cycles),
        train["unit_number"].nunique(),
        test["unit_number"].nunique(),
        len(rul),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingestão do C-MAPSS FD004 para raw.*")
    parser.add_argument("--raw-dir", type=Path, default=CMAPSS_RAW_DIR)
    args = parser.parse_args()
    run(args.raw_dir)
