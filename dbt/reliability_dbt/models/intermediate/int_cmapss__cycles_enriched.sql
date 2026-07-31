with cycles as (
    select * from {{ ref('stg_cmapss__cycles') }}
),

assets as (
    select * from {{ ref('stg_asset_master') }}
),

rul as (
    select * from {{ ref('stg_cmapss__rul') }}
)

select
    cycles.cycle_id,
    cycles.unit_number,
    cycles.dataset_split,
    cycles.time_in_cycles,
    assets.asset_id,
    assets.criticality,
    assets.plant_code,
    assets.cmapss_max_cycle,
    case
        when cycles.dataset_split = 'train'
            then assets.cmapss_max_cycle - cycles.time_in_cycles
        else (assets.cmapss_max_cycle + rul.rul) - cycles.time_in_cycles
    end as cycles_to_failure_estimate,
    case
        when cycles.dataset_split = 'test' then rul.rul
    end as rul_at_last_cycle
from cycles
left join assets
    on cycles.unit_number = assets.cmapss_unit_number
    and cycles.dataset_split = assets.cmapss_dataset_split
left join rul
    on cycles.unit_number = rul.unit_number
    and cycles.dataset_split = rul.dataset_split
