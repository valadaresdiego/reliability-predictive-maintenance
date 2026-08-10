-- Falha se o grao declarado de mart_reliability_monthly (asset_id, year_month)
-- tiver duplicatas. Ver nota em assert_segment_grain_is_unique.sql sobre nao
-- usar dbt_utils.
select
    asset_id,
    year_month,
    count(*) as n_rows
from {{ ref('mart_reliability_monthly') }}
group by asset_id, year_month
having count(*) > 1
