-- Linhas de custo FI/CO enriquecidas com a ordem que as originou e com o ativo.
--
-- Ate aqui stg_finance_costs so era usado por um teste singular: todo custo
-- nos marts vinha de maintenance_orders.total_cost, e a estrutura de linhas
-- por cost element (que e o que torna o dataset parecido com SAP FI/CO de
-- verdade) nao era modelada em lugar nenhum.
select
    fc.cost_line_id,
    fc.order_id,
    fc.cost_element,
    fc.cost_category,
    fc.amount,
    fc.currency,
    fc.posting_date,
    fc.fiscal_year,
    fc.fiscal_period,
    mo.asset_id,
    mo.order_type,
    mo.is_breakdown,
    mo.equipment_type,
    mo.plant_code,
    mo.criticality
from {{ ref('stg_finance_costs') }} fc
inner join {{ ref('int_maintenance__order_enriched') }} mo on fc.order_id = mo.order_id
