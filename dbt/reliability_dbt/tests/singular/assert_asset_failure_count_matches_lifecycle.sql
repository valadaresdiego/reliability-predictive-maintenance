-- Falha se n_failures_total do mart nao bater com n_historical_failures +
-- (1 se train) do dim_asset -- mesma regra de assert_breakdown_order_count_matches_lifecycle,
-- verificada agora na camada mart.
select
    m.asset_id,
    m.n_failures_total,
    da.n_historical_failures + case when da.cmapss_dataset_split = 'train' then 1 else 0 end as expected
from {{ ref('mart_reliability_by_asset') }} m
join {{ ref('dim_asset') }} da on m.asset_id = da.asset_id
where m.n_failures_total != da.n_historical_failures + case when da.cmapss_dataset_split = 'train' then 1 else 0 end
