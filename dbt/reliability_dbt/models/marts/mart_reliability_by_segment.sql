-- Grao: (equipment_type, plant_code, criticality), so combinacoes observadas.
-- Mesma ressalva do mart_reliability_by_asset: colunas de razao nao sao
-- aditivas, o mart expoe as somas brutas para permitir re-agregacao correta.
with lifecycle_agg as (
    select
        equipment_type,
        plant_code,
        criticality,
        count(*) filter (where failure_date is not null) as n_failures_total,
        sum(uptime_days) filter (where failure_date is not null) as total_uptime_days
    from {{ ref('int_reliability__lifecycle_runs_enriched') }}
    group by equipment_type, plant_code, criticality
),

order_agg as (
    select
        equipment_type,
        plant_code,
        criticality,
        count(*) filter (where is_breakdown) as n_repairs,
        sum(downtime_hours) filter (where is_breakdown) as total_downtime_hours_corrective,
        sum(total_cost) filter (where order_type = 'preventive') as total_cost_preventive,
        sum(total_cost) filter (where order_type = 'predictive') as total_cost_predictive,
        sum(total_cost) filter (where order_type = 'corrective') as total_cost_corrective,
        sum(total_cost) as total_cost
    from {{ ref('int_maintenance__order_enriched') }}
    group by equipment_type, plant_code, criticality
),

production_agg as (
    select
        equipment_type,
        plant_code,
        criticality,
        sum(lost_volume) as total_production_lost,
        sum(downtime_hours) as total_downtime_hours_all,
        count(*) as n_days
    from {{ ref('int_production__daily_enriched') }}
    group by equipment_type, plant_code, criticality
),

asset_counts as (
    select equipment_type, plant_code, criticality, count(*) as asset_count
    from {{ ref('dim_asset') }}
    group by equipment_type, plant_code, criticality
)

select
    ac.equipment_type,
    ac.plant_code,
    ac.criticality,
    ac.asset_count,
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
from asset_counts ac
left join lifecycle_agg
    on ac.equipment_type = lifecycle_agg.equipment_type
    and ac.plant_code = lifecycle_agg.plant_code
    and ac.criticality = lifecycle_agg.criticality
left join order_agg
    on ac.equipment_type = order_agg.equipment_type
    and ac.plant_code = order_agg.plant_code
    and ac.criticality = order_agg.criticality
left join production_agg
    on ac.equipment_type = production_agg.equipment_type
    and ac.plant_code = production_agg.plant_code
    and ac.criticality = production_agg.criticality
