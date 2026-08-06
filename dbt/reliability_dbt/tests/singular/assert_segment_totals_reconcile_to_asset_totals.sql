-- Falha se as somas brutas do mart por segmento nao baterem com a soma das
-- mesmas colunas no mart por ativo (reconciliacao cruzada de granularidade).
with segment_totals as (
    select
        sum(total_cost) as total_cost,
        sum(total_downtime_hours_corrective) as total_downtime_hours_corrective,
        sum(n_failures_total) as n_failures_total
    from {{ ref('mart_reliability_by_segment') }}
),

asset_totals as (
    select
        sum(total_cost) as total_cost,
        sum(total_downtime_hours_corrective) as total_downtime_hours_corrective,
        sum(n_failures_total) as n_failures_total
    from {{ ref('mart_reliability_by_asset') }}
)

select
    segment_totals.total_cost as segment_total_cost,
    asset_totals.total_cost as asset_total_cost,
    segment_totals.total_downtime_hours_corrective as segment_downtime,
    asset_totals.total_downtime_hours_corrective as asset_downtime,
    segment_totals.n_failures_total as segment_failures,
    asset_totals.n_failures_total as asset_failures
from segment_totals, asset_totals
where abs(segment_totals.total_cost - asset_totals.total_cost) > 0.01
   or abs(segment_totals.total_downtime_hours_corrective - asset_totals.total_downtime_hours_corrective) > 0.01
   or segment_totals.n_failures_total != asset_totals.n_failures_total
