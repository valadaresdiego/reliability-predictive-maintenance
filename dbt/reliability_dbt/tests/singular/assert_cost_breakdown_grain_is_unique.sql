-- Falha se o grao declarado de mart_maintenance_cost_breakdown
-- (asset_id, cost_element) tiver duplicatas.
select
    asset_id,
    cost_element,
    count(*) as n_rows
from {{ ref('mart_maintenance_cost_breakdown') }}
group by asset_id, cost_element
having count(*) > 1
