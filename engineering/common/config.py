"""Configuração central: paths do repositório e variáveis de ambiente."""

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(REPO_ROOT / ".env")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
RANDOM_SEED = int(os.environ.get("RANDOM_SEED", "42"))

# Os CSVs de referencia (plantas, tipos de equipamento, tipos de ordem, cost
# elements) sao seeds do dbt e ficam dentro do projeto dbt -- e territorio
# canonico de seed, e mantem a config de build do dbt sem escapar da propria
# raiz (antes era seed-paths: ["../../reference_data"], o que impediria
# extrair o projeto dbt para outro repositorio). Os geradores sinteticos leem
# os mesmos arquivos para produzir dados consistentes com as dimensoes.
# Ver docs/adr/0001-monorepo.md.
REFERENCE_DATA_DIR = REPO_ROOT / "dbt" / "reliability_dbt" / "seeds"
CMAPSS_RAW_DIR = REPO_ROOT / "data" / "raw" / "cmapss"
CMAPSS_SAMPLE_DIR = REPO_ROOT / "data" / "samples" / "cmapss_fd004_sample"
SYNTHETIC_RULES_PATH = REPO_ROOT / "engineering" / "synthetic" / "rules_config.yaml"

RAW_SCHEMA = "raw"


def require_database_url() -> str:
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL não configurada. Copie .env.example para .env e "
            "preencha a connection string do Supabase (pooler em modo session, "
            "porta 5432 — não o pooler em modo transaction)."
        )
    return DATABASE_URL
