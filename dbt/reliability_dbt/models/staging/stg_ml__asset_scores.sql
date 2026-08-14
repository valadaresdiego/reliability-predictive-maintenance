-- Staging 1:1 das predicoes publicadas por engineering/ml/score.py.
--
-- O prefixo stg_ml__ segue a mesma convencao dos demais staging por dominio.
-- Nao ha regra de negocio aqui: tipagem e nomes, como nas outras camadas de
-- staging. A interpretacao (faixa de risco, prioridade) vive no mart, onde
-- pode ser cruzada com o cadastro e com os KPIs de confiabilidade.

select
    asset_id,
    unit_number,
    scored_at_cycle,
    predicted_rul,
    rul_model_name,
    rul_model_version,
    anomaly_score,
    anomaly_threshold,
    anomaly_alarm,
    anomaly_alarm_cycle,
    cycles_since_alarm,
    fault_mode_cluster,
    -- Norma do desvio de fim de vida ANTES da normalizacao. Valor baixo
    -- significa que a unidade ainda nao degradou o suficiente para a direcao
    -- do desvio ser sinal em vez de ruido -- ou seja, a atribuicao de modo de
    -- falha existe mas nao merece confianca. Ver docs/phase3-anomaly.md.
    fault_mode_deviation,
    _ingested_at as scored_at
from {{ source('ml', 'asset_scores') }}
