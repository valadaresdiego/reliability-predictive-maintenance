-- Falha se downtime_hours estiver fora da faixa valida de um dia (0-24h).
select *
from {{ ref('stg_production') }}
where downtime_hours < 0 or downtime_hours > 24
