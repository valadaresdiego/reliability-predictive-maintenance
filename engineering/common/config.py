"""Configuração central: paths do repositório e variáveis de ambiente."""
import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(REPO_ROOT / ".env")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
RANDOM_SEED = int(os.environ.get("RANDOM_SEED", "42"))

REFERENCE_DATA_DIR = REPO_ROOT / "reference_data"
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
