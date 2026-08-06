select
    log_id,
    asset_id,
    cmapss_unit_number,
    cmapss_cycle,
    lifecycle_seq,
    is_current_lifecycle,
    cycle_in_lifecycle,
    event_timestamp::timestamp as event_timestamp,
    event_type,
    severity,
    description
from {{ source('raw', 'maintenance_logs') }}
