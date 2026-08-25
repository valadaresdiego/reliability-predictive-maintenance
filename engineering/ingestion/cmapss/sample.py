"""Prepara a amostra versionada do C-MAPSS com os nomes de arquivo reais.

Os arquivos completos do FD004 (~17 MB) nao sao versionados, mas uma amostra
pequena de cada um esta em data/samples/cmapss_fd004_sample/ com sufixo
`_sample`. O extractor espera os nomes originais (train_FD004.txt etc), entao
tanto a fixture do pytest quanto o CI precisam copiar a amostra renomeando.
Esta funcao e o unico lugar onde esse mapeamento existe.
"""

import shutil
from pathlib import Path

from engineering.common.config import CMAPSS_SAMPLE_DIR

SAMPLE_FILE_MAPPING = {
    "train_FD004_sample.txt": "train_FD004.txt",
    "test_FD004_sample.txt": "test_FD004.txt",
    "RUL_FD004_sample.txt": "RUL_FD004.txt",
}


def stage_sample_files(dest_dir: str | Path) -> Path:
    """Copia a amostra para `dest_dir` com os nomes reais e devolve o diretorio."""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    for src_name, dst_name in SAMPLE_FILE_MAPPING.items():
        shutil.copy(CMAPSS_SAMPLE_DIR / src_name, dest / dst_name)
    return dest


if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "build/cmapss_sample"
    print(stage_sample_files(target))
