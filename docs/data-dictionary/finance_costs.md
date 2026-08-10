# Dados Financeiros de Custos de Manutenção (`raw.finance_costs`)

Sintético, estilo SAP FI/CO (`CSKS`/cost center, `KSTAR`/cost element).

| Coluna | Tipo | Descrição |
|---|---|---|
| `cost_line_id` | text | Chave primária |
| `order_id` | text | FK para `raw.maintenance_orders.order_id` |
| `cost_center` | text | Copiado da ordem |
| `cost_element` | text | FK para `dbt/reliability_dbt/seeds/cost_elements.csv` |
| `cost_category` | text | `labor` / `material` / `services` / `contractor` |
| `amount` | numeric | Valor da linha |
| `currency` | text | `BRL` |
| `posting_date` | date | Próximo ao fechamento da ordem |
| `fiscal_year` | int | Derivado de `posting_date` |
| `fiscal_period` | int | Mês fiscal (1-12), derivado de `posting_date` |

## Regra de geração

1-4 linhas por `maintenance_order`, usando `dbt/reliability_dbt/seeds/cost_elements.csv`; valores proporcionais ao tipo de ordem, duração do downtime e criticidade do ativo. `total_cost` em `raw.maintenance_orders` é a soma destas linhas para o mesmo `order_id`.
