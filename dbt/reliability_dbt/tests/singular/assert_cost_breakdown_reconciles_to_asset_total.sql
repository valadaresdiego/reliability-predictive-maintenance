-- Falha se a soma das linhas de custo FI/CO por ativo nao bater com o
-- total_cost do mart de confiabilidade.
--
-- Este e o teste que fecha o circuito entre as duas fontes de custo do
-- projeto: finance_costs (linhas por cost element) e maintenance_orders
-- (total por ordem). Antes nada verificava que as duas contavam a mesma
-- historia -- os marts usavam so a segunda e a primeira ficava orfa.
--
-- Tolerancia derivada do arredondamento, nao chutada: o gerador divide o
-- total de cada ordem em ate 4 linhas, cada uma arredondada a 2 casas, entao
-- o erro por ordem e no maximo 4 * 0,005 = 0,02. Um ativo com N ordens
-- acumula ate 0,02*N. Uma tolerancia fixa nao serve porque a contagem de
-- ordens varia de 8 a 39 entre os ativos (o erro observado chega a 0,06).
-- O + 0,01 cobre o arredondamento da propria soma.
with breakdown_sum as (
    select asset_id, sum(total_amount) as total_amount
    from {{ ref('mart_maintenance_cost_breakdown') }}
    group by asset_id
),

order_counts as (
    select asset_id, count(*) as n_orders
    from {{ ref('stg_maintenance_orders') }}
    group by asset_id
),

asset_total as (
    select asset_id, total_cost
    from {{ ref('mart_reliability_by_asset') }}
)

select
    asset_total.asset_id,
    coalesce(breakdown_sum.total_amount, 0) as breakdown_total,
    asset_total.total_cost as reliability_total,
    abs(coalesce(breakdown_sum.total_amount, 0) - asset_total.total_cost) as diff,
    coalesce(order_counts.n_orders, 0) as n_orders,
    0.02 * coalesce(order_counts.n_orders, 0) + 0.01 as tolerance
from asset_total
left join breakdown_sum on asset_total.asset_id = breakdown_sum.asset_id
left join order_counts on asset_total.asset_id = order_counts.asset_id
where abs(coalesce(breakdown_sum.total_amount, 0) - asset_total.total_cost)
    > 0.02 * coalesce(order_counts.n_orders, 0) + 0.01
