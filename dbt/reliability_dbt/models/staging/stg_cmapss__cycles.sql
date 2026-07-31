select
    md5(unit_number::text || '-' || dataset_split || '-' || time_in_cycles::text) as cycle_id,
    unit_number,
    dataset_split,
    time_in_cycles,
    op_setting_1,
    op_setting_2,
    op_setting_3,
    sensor_01, sensor_02, sensor_03, sensor_04, sensor_05, sensor_06, sensor_07,
    sensor_08, sensor_09, sensor_10, sensor_11, sensor_12, sensor_13, sensor_14,
    sensor_15, sensor_16, sensor_17, sensor_18, sensor_19, sensor_20, sensor_21,
    source_file_name
from {{ source('raw', 'cmapss_cycles') }}
