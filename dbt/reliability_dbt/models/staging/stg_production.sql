select
    production_id,
    plant_code,
    asset_id,
    production_date::date as production_date,
    planned_volume,
    produced_volume,
    uom,
    downtime_hours,
    cmapss_unit_number
from {{ source('raw', 'production') }}
