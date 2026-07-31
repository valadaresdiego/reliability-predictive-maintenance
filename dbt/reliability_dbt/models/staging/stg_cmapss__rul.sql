select
    unit_number,
    rul,
    dataset_split
from {{ source('raw', 'cmapss_rul') }}
