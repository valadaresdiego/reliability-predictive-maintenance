import pytest

from engineering.ingestion.cmapss.sample import stage_sample_files


@pytest.fixture
def cmapss_raw_dir(tmp_path):
    """Copia a fixture pequena versionada para um dir temporario com os nomes reais dos arquivos."""
    return stage_sample_files(tmp_path)
