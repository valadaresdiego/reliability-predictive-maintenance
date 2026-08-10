select
    lr.lifecycle_run_id,
    lr.asset_id,
    lr.cmapss_unit_number,
    lr.lifecycle_seq,
    lr.is_current_lifecycle,
    lr.run_start_date,
    lr.run_length_cycles,
    lr.anomaly_cycle,
    lr.failure_cycle,
    lr.failure_date,
    lr.run_end_date,
    lr.is_censored,
    lr.data_source,
    da.equipment_type,
    da.plant_code,
    da.criticality,
    case
        when lr.failure_date is not null
            then extract(epoch from (lr.failure_date - lr.run_start_date)) / 86400.0
    end as uptime_days
-- stg_asset_master em vez de dim_asset: ver nota em
-- int_maintenance__order_enriched.sql (intermediate nao deve depender de marts).
from {{ ref('stg_asset_lifecycle_runs') }} lr
left join {{ ref('stg_asset_master') }} da on lr.asset_id = da.asset_id
