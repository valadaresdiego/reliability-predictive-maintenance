import shutil

import pytest

from engineering.common.config import CMAPSS_SAMPLE_DIR


@pytest.fixture
def cmapss_raw_dir(tmp_path):
    """Copia a fixture pequena versionada para um dir temporario com os nomes reais dos arquivos."""
    mapping = {
        "train_FD004_sample.txt": "train_FD004.txt",
        "test_FD004_sample.txt": "test_FD004.txt",
        "RUL_FD004_sample.txt": "RUL_FD004.txt",
    }
    for src_name, dst_name in mapping.items():
        shutil.copy(CMAPSS_SAMPLE_DIR / src_name, tmp_path / dst_name)
    return tmp_path
