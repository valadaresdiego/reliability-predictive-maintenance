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
from {{ ref('stg_production') }} p
left join {{ ref('dim_asset') }} da on p.asset_id = da.asset_id
