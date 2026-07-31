select
    cycle_id,
    asset_id,
    unit_number,
    dataset_split,
    time_in_cycles,
    cycles_to_failure_estimate,
    rul_at_last_cycle
from {{ ref('int_cmapss__cycles_enriched') }}
