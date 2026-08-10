-- Falha se a soma de total_cost_in_month por ativo no mart mensal nao bater
-- com o total_cost do mart por ativo.
--
-- Guarda um risco estrutural real: mart_reliability_monthly monta o grao a
-- partir de monthly_production e traz o custo por left join. Uma ordem cujo
-- mes de actual_start nao tenha linha de producao para aquele ativo sumiria
-- silenciosamente do custo mensal, sem nenhum teste acusando. Este teste
-- transforma esse descarte em falha de build.
with monthly_sum as (
    select asset_id, sum(total_cost_in_month) as total_cost
    from {{ ref('mart_reliability_monthly') }}
    group by asset_id
),

asset_total as (
    select asset_id, total_cost
    from {{ ref('mart_reliability_by_asset') }}
)

select
    asset_total.asset_id,
    coalesce(monthly_sum.total_cost, 0) as monthly_total,
    asset_total.total_cost as asset_total
from asset_total
left join monthly_sum on asset_total.asset_id = monthly_sum.asset_id
where abs(coalesce(monthly_sum.total_cost, 0) - asset_total.total_cost) > 0.01
