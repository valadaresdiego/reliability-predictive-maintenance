-- Falha se o numero de ordens corretivas/breakdown de um ativo nao bater com
-- o numero de ciclos de vida que terminaram em falha (n_historical_failures
-- ciclos historicos + o ciclo atual, se o ativo for train).
with expected as (
    select
        asset_id,
        n_historical_failures + case when cmapss_dataset_split = 'train' then 1 else 0 end as expected_corrective_count
    from {{ ref('dim_asset') }}
),

actual as (
    select asset_id, count(*) as actual_corrective_count
    from {{ ref('stg_maintenance_orders') }}
    where order_type = 'corrective' and breakdown_indicator = true
    group by asset_id
)

select
    expected.asset_id,
    expected.expected_corrective_count,
    coalesce(actual.actual_corrective_count, 0) as actual_corrective_count
from expected
left join actual using (asset_id)
where coalesce(actual.actual_corrective_count, 0) != expected.expected_corrective_count
