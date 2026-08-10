select
    p.production_id,
    p.asset_id,
    p.plant_code,
    p.production_date,
    p.planned_volume,
    p.produced_volume,
    p.uom,
    p.downtime_hours,
    da.equipment_type,
    da.criticality,
    (p.planned_volume - p.produced_volume) as lost_volume
-- stg_asset_master em vez de dim_asset: ver nota em
-- int_maintenance__order_enriched.sql (intermediate nao deve depender de marts).
from {{ ref('stg_production') }} p
left join {{ ref('stg_asset_master') }} da on p.asset_id = da.asset_id
