-- Grao: 1 linha por asset_id. mtbf_days/mttr_hours/availability_pct/etc sao
-- razoes calculadas aqui -- se for re-agregar em outro nivel, use as colunas
-- brutas (total_uptime_days, n_failures_total, total_downtime_hours_corrective,
-- n_repairs) e recalcule a razao, nunca faca media de razoes ja prontas.
with lifecycle_agg as (
    select
        asset_id,
        count(*) filter (where failure_date is not null) as n_failures_total,
        sum(uptime_days) filter (where failure_date is not null) as total_uptime_days,
        max(failure_date) as last_failure_date
    from {{ ref('int_reliability__lifecycle_runs_enriched') }}
    group by asset_id
),

order_agg as (
    select
        asset_id,
        count(*) filter (where is_breakdown) as n_repairs,
        sum(downtime_hours) filter (where is_breakdown) as total_downtime_hours_corrective,
        sum(total_cost) filter (where order_type = 'preventive') as total_cost_preventive,
        sum(total_cost) filter (where order_type = 'predictive') as total_cost_predictive,
        sum(total_cost) filter (where order_type = 'corrective') as total_cost_corrective,
        sum(total_cost) as total_cost
    from {{ ref('int_maintenance__order_enriched') }}
    group by asset_id
),

production_agg as (
    select
        asset_id,
        sum(lost_volume) as total_production_lost,
        sum(downtime_hours) as total_downtime_hours_all,
        count(*) as n_days
    from {{ ref('int_production__daily_enriched') }}
    group by asset_id
),

fleet_ref_date as (
    select max(production_date) as ref_date
    from {{ ref('int_production__daily_enriched') }}
)

select
    da.asset_id,
    da.equipment_type,
    da.plant_code,
    da.criticality,
    da.cmapss_dataset_split,
    da.install_date,
    da.current_cycle_start_date,
    coalesce(lifecycle_agg.n_failures_total, 0) as n_failures_total,
    coalesce(lifecycle_agg.total_uptime_days, 0) as total_uptime_days,
    case
        when coalesce(lifecycle_agg.n_failures_total, 0) > 0
            then lifecycle_agg.total_uptime_days / lifecycle_agg.n_failures_total
    end as mtbf_days,
    coalesce(order_agg.n_repairs, 0) as n_repairs,
    coalesce(order_agg.total_downtime_hours_corrective, 0) as total_downtime_hours_corrective,
    case
        when coalesce(order_agg.n_repairs, 0) > 0
            then order_agg.total_downtime_hours_corrective / order_agg.n_repairs
    end as mttr_hours,
    case
        when coalesce(production_agg.n_days, 0) > 0
            then 100.0 * (1 - (production_agg.total_downtime_hours_all / (production_agg.n_days * 24.0)))
    end as availability_pct,
    fleet_ref_date.ref_date - lifecycle_agg.last_failure_date::date as days_since_last_failure,
    coalesce(order_agg.total_cost, 0) as total_cost,
    coalesce(order_agg.total_cost_preventive, 0) as total_cost_preventive,
    coalesce(order_agg.total_cost_predictive, 0) as total_cost_predictive,
    coalesce(order_agg.total_cost_corrective, 0) as total_cost_corrective,
    case
        when coalesce(order_agg.total_downtime_hours_corrective, 0) > 0
            then order_agg.total_cost_corrective / order_agg.total_downtime_hours_corrective
    end as cost_per_downtime_hour,
    case
        when coalesce(lifecycle_agg.total_uptime_days, 0) > 0
            then lifecycle_agg.n_failures_total / (lifecycle_agg.total_uptime_days / 365.0)
    end as failure_rate_per_year,
    coalesce(production_agg.total_production_lost, 0) as total_production_lost
from {{ ref('dim_asset') }} da
left join lifecycle_agg on da.asset_id = lifecycle_agg.asset_id
left join order_agg on da.asset_id = order_agg.asset_id
left join production_agg on da.asset_id = production_agg.asset_id
cross join fleet_ref_date
