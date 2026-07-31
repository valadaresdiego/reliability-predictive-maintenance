select
    asset_id,
    cmapss_unit_number,
    cmapss_dataset_split,
    equipment_type,
    manufacturer,
    model,
    serial_number,
    plant_code,
    functional_location,
    cost_center,
    criticality,
    install_date,
    status
from {{ ref('stg_asset_master') }}
