-- Falha se rul_capped sair do intervalo [0, cmapss_rul_cap] ou divergir de
-- least(rul_raw, cap). Guarda o alvo de regressao da Fase 3 contra um cap mal
-- aplicado (que passaria despercebido: o modelo treinaria e so entregaria
-- metricas piores).
select
    cycle_id,
    rul_raw,
    rul_capped
from {{ ref('mart_ml_features_cmapss') }}
where rul_capped < 0
   or rul_capped > {{ var('cmapss_rul_cap') }}
   or rul_capped != least(rul_raw, {{ var('cmapss_rul_cap') }})
