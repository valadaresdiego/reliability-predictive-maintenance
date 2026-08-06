-- Falha se a soma de produced_volume por ativo no mart mensal nao bater com
-- a soma diaria original em stg_production.
with monthly_sum as (
    select asset_id, sum(produced_volume) as produced_volume
    from {{ ref('mart_reliability_monthly') }}
    group by asset_id
),

daily_sum as (
    select asset_id, sum(produced_volume) as produced_volume
    from {{ ref('stg_production') }}
    group by asset_id
)

select
    monthly_sum.asset_id,
    monthly_sum.produced_volume as monthly_total,
    daily_sum.produced_volume as daily_total
from monthly_sum
join daily_sum on monthly_sum.asset_id = daily_sum.asset_id
where abs(monthly_sum.produced_volume - daily_sum.produced_volume) > 0.01
