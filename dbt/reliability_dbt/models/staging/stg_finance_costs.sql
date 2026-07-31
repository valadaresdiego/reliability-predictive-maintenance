select
    cost_line_id,
    order_id,
    cost_center,
    cost_element,
    cost_category,
    amount,
    currency,
    posting_date::date as posting_date,
    fiscal_year,
    fiscal_period
from {{ source('raw', 'finance_costs') }}
