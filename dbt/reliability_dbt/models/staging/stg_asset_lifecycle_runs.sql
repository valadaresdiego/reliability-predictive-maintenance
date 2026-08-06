select
    lifecycle_run_id,
    asset_id,
    cmapss_unit_number,
    lifecycle_seq,
    is_current_lifecycle,
    run_start_date::timestamp as run_start_date,
    run_length_cycles,
    anomaly_cycle,
    failure_cycle,
    failure_date::timestamp as failure_date,
    run_end_date::timestamp as run_end_date,
    is_censored,
    data_source
from {{ source('raw', 'asset_lifecycle_runs') }}
