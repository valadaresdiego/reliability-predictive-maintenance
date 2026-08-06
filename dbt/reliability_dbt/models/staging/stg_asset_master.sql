select
    asset_id,
    cmapss_unit_number,
    cmapss_dataset_split,
    cmapss_max_cycle,
    equipment_type,
    manufacturer,
    model,
    serial_number,
    plant_code,
    functional_location,
    cost_center,
    criticality,
    install_date::date as install_date,
    current_cycle_start_date::date as current_cycle_start_date,
    n_historical_failures,
    status
from {{ source('raw', 'asset_master') }}
