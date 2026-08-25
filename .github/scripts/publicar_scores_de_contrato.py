"""Publica um `ml.asset_scores` de CONTRATO, para o CI. Nao e um modelo.

## Por que isto existe

O job do dbt roda ingestao -> dados sinteticos -> `dbt build` contra um Postgres
efemero, sem secret nenhum. Mas `mart_asset_health` -- a entrega da Fase 4 --
consome `ml.asset_scores`, que e produzida por `engineering/ml/score.py` a
partir de um modelo promovido no MLflow. Treinar e pontuar no CI custaria
minutos e exigiria um registry.

O resultado foi que o `dbt build` do CI quebrava com "relation ml.asset_scores
does not exist", derrubando 2 testes e PULANDO 21 modelos -- inclusive o mart de
saude e tudo abaixo dele. O workflow foi escrito na Fase 2; as Fases 3 e 4
acrescentaram essa dependencia e ninguem voltou aqui.

Havia duas saidas. Excluir o subgrafo de ML do build (`--exclude source:ml+`)
seria mais simples e deixaria a entrega principal da Fase 4 FORA do CI --
justamente onde uma regressao doeria. Esta e a outra: publicar uma tabela com o
CONTRATO certo, para que o staging, o mart, a matriz de prioridade e os testes
de grao rodem de verdade.

## O que este script NAO afirma

Os numeros aqui nao tem valor preditivo nenhum. Sao derivados do `unit_number`
por aritmetica, so para cobrir as faixas de risco e os dois estados de alarme --
se todos os ativos caissem na mesma faixa, o mart passaria sem exercitar a
matriz. O que se verifica e a FORMA: colunas, tipos, grao, e o comportamento do
SQL a jusante.

Vive em `.github/scripts/` de proposito. Em `engineering/ml/` ele ficaria ao
lado do `score.py` de verdade, e um dia alguem rodaria o errado contra o
Supabase -- sobrescrevendo predicoes reais com aritmetica de brinquedo. A guarda
em `_recusar_fora_do_ci` e a segunda defesa; a localizacao e a primeira.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from engineering.common.db import get_engine, read_table, write_table  # noqa: E402
from engineering.common.logging_utils import get_logger  # noqa: E402

logger = get_logger(__name__)

SCHEMA = "ml"
TABELA = "asset_scores"

# Mesmo teto do treino (ADR 0006). Repetido aqui, e nao importado de
# `engineering.ml`, para que este script nao arraste o pacote de ML inteiro.
RUL_MAX = 125.0


def _recusar_fora_do_ci() -> None:
    """Segunda defesa contra rodar isto onde ha predicao de verdade.

    `write_table` derruba e recria a tabela. Rodar este script contra o Supabase
    substituiria as predicoes do modelo promovido por aritmetica de brinquedo --
    e o sintoma seria uma fila de manutencao plausivel e completamente falsa.
    """
    if os.environ.get("CI") == "true":
        return
    raise SystemExit(
        "Recusando: este script publica dados de CONTRATO, sem valor preditivo, "
        "e sobrescreve ml.asset_scores. Ele so roda com CI=true. Para gerar "
        "predicoes de verdade use `python -m engineering.ml.score`."
    )


def gerar(ativos: pd.DataFrame) -> pd.DataFrame:
    """Um score por ativo em operacao, cobrindo as faixas de risco e o alarme.

    Determinista: o CI nao pode falhar ou passar conforme a sorte.
    """
    em_operacao = ativos[ativos["cmapss_dataset_split"] == "test"].copy()
    unidade = em_operacao["cmapss_unit_number"].astype(int)

    # Espalha o RUL pelas faixas que a macro `rul_risk_band` separa. Com todos
    # os ativos na mesma faixa, o mart passaria sem exercitar a matriz.
    rul = (unidade * 37 % int(RUL_MAX + 1)).astype(float)

    return pd.DataFrame(
        {
            "asset_id": em_operacao["asset_id"].to_numpy(),
            "unit_number": unidade.to_numpy(),
            "scored_at_cycle": em_operacao["cmapss_max_cycle"].fillna(1).astype(int).to_numpy(),
            "predicted_rul": rul.clip(0.0, RUL_MAX).to_numpy(),
            "rul_model_name": "contrato-ci",
            "rul_model_version": "0",
            "anomaly_score": (unidade % 10 / 10.0).astype(float).to_numpy(),
            "anomaly_threshold": 0.5,
            # Os DOIS estados precisam aparecer: o alarme escala a faixa de
            # risco em um nivel, e essa regra so e exercitada se houver alarme.
            "anomaly_alarm": (unidade % 3 == 0).to_numpy(),
            "anomaly_alarm_cycle": (unidade % 7).astype(int).to_numpy(),
            "cycles_since_alarm": (unidade % 5).astype(int).to_numpy(),
            "fault_mode_cluster": (unidade % 3).astype(int).to_numpy(),
            "fault_mode_deviation": (unidade % 4 / 2.0).astype(float).to_numpy(),
        }
    )


def main() -> int:
    _recusar_fora_do_ci()

    engine = get_engine()
    ativos = read_table("asset_master", engine=engine, schema="raw")
    scores = gerar(ativos)

    if scores.empty:
        logger.error("Nenhum ativo com split 'test' em raw.asset_master -- nada a publicar.")
        return 1

    linhas = write_table(scores, TABELA, engine=engine, schema=SCHEMA)
    logger.info(
        "Publicadas %d linhas de CONTRATO em %s.%s (sem valor preditivo, so para o CI).",
        linhas,
        SCHEMA,
        TABELA,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
