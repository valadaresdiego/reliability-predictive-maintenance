-- Grao: (asset_id, year_month). Atributos do ativo desnormalizados para
-- slicing direto no Power BI (Fase 4) sem join adicional.
with daily as (
    select
        asset_id,
        equipment_type,
        plant_code,
        criticality,
        date_trunc('month', production_date)::date as year_month,
        planned_volume,
        produced_volume,
        lost_volume,
        downtime_hours
    from {{ ref('int_production__daily_enriched') }}
),

monthly_production as (
    select
        asset_id,
        equipment_type,
        plant_code,
        criticality,
        year_month,
        sum(planned_volume) as planned_volume,
        sum(produced_volume) as produced_volume,
        sum(lost_volume) as lost_volume,
        sum(downtime_hours) as downtime_hours,
        count(*) as days_in_month
    from daily
    group by asset_id, equipment_type, plant_code, criticality, year_month
),

monthly_failures as (
    select
        asset_id,
        date_trunc('month', actual_start)::date as year_month,
        count(*) as n_failure_events_in_month
    from {{ ref('int_maintenance__order_enriched') }}
    where is_breakdown
    group by asset_id, date_trunc('month', actual_start)
),

monthly_costs as (
    select
        asset_id,
        date_trunc('month', actual_end)::date as year_month,
        sum(total_cost) as total_cost_in_month
    from {{ ref('int_maintenance__order_enriched') }}
    group by asset_id, date_trunc('month', actual_end)
)

select
    mp.asset_id,
    mp.equipment_type,
    mp.plant_code,
    mp.criticality,
    mp.year_month,
    mp.planned_volume,
    mp.produced_volume,
    mp.lost_volume,
    mp.downtime_hours,
    mp.days_in_month,
    100.0 * (1 - (mp.downtime_hours / (mp.days_in_month * 24.0))) as availability_pct,
    coalesce(mf.n_failure_events_in_month, 0) as n_failure_events_in_month,
    coalesce(mc.total_cost_in_month, 0) as total_cost_in_month
from monthly_production mp
left join monthly_failures mf on mp.asset_id = mf.asset_id and mp.year_month = mf.year_month
left join monthly_costs mc on mp.asset_id = mc.asset_id and mp.year_month = mc.year_month
