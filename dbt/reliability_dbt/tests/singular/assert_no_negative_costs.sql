-- Falha se existir qualquer custo negativo em finance_costs ou maintenance_orders.
select 'finance_costs' as source_table, cost_line_id as id, amount as value
from {{ ref('stg_finance_costs') }}
where amount < 0

union all

select 'maintenance_orders' as source_table, order_id as id, total_cost as value
from {{ ref('stg_maintenance_orders') }}
where total_cost < 0
