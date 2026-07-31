-- Falha se algum ativo train nao tiver exatamente 1 ordem corretiva/breakdown
-- (o C-MAPSS train e run-to-failure completo, entao a falha e certa).
with train_assets as (
    select asset_id
    from {{ ref('dim_asset') }}
    where cmapss_dataset_split = 'train'
),

breakdown_orders as (
    select asset_id, count(*) as breakdown_count
    from {{ ref('stg_maintenance_orders') }}
    where order_type = 'corrective' and breakdown_indicator = true
    group by asset_id
)

select
    train_assets.asset_id,
    coalesce(breakdown_orders.breakdown_count, 0) as breakdown_count
from train_assets
left join breakdown_orders using (asset_id)
where coalesce(breakdown_orders.breakdown_count, 0) != 1
