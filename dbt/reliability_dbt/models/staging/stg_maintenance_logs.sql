select
    log_id,
    asset_id,
    cmapss_unit_number,
    cmapss_cycle,
    event_timestamp::timestamp as event_timestamp,
    event_type,
    severity,
    description
from {{ source('raw', 'maintenance_logs') }}
