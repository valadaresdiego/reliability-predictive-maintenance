select
    mo.order_id,
    mo.order_type,
    mo.asset_id,
    mo.status,
    mo.priority,
    mo.breakdown_indicator,
    mo.created_date,
    mo.planned_start,
    mo.planned_end,
    mo.actual_start,
    mo.actual_end,
    mo.cost_center,
    mo.total_cost,
    mo.currency,
    mo.lifecycle_seq,
    mo.is_current_lifecycle,
    da.equipment_type,
    da.plant_code,
    da.criticality,
    extract(epoch from (mo.actual_end - mo.actual_start)) / 3600.0 as downtime_hours,
    (mo.order_type = 'corrective' and mo.breakdown_indicator) as is_breakdown
-- Junta com stg_asset_master, NAO com dim_asset: dim_asset e um modelo de
-- marts, e intermediate depender de marts inverteria a direcao
-- staging -> intermediate -> marts. dim_asset e passthrough puro de
-- stg_asset_master, entao o resultado e identico.
from {{ ref('stg_maintenance_orders') }} mo
left join {{ ref('stg_asset_master') }} da on mo.asset_id = da.asset_id
