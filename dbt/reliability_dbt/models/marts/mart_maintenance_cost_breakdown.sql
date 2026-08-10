-- Grao: (asset_id, cost_element). Decompoe o custo de manutencao de cada
-- ativo nos elementos de custo do FI/CO (mao de obra propria, contratada,
-- pecas, consumiveis, servicos de terceiros).
--
-- Responde "onde o dinheiro de manutencao esta indo", que os marts de
-- confiabilidade nao respondem: la o custo aparece so agregado por tipo de
-- ordem (preventiva/preditiva/corretiva).
--
-- A soma de amount por ativo reconcilia com mart_reliability_by_asset.
-- total_cost, garantido por assert_cost_breakdown_reconciles_to_asset_total.
with cost_agg as (
    select
        asset_id,
        cost_element,
        cost_category,
        count(*) as n_cost_lines,
        sum(amount) as total_amount,
        sum(amount) filter (where order_type = 'preventive') as amount_preventive,
        sum(amount) filter (where order_type = 'predictive') as amount_predictive,
        sum(amount) filter (where order_type = 'corrective') as amount_corrective,
        sum(amount) filter (where is_breakdown) as amount_breakdown
    from {{ ref('int_finance__cost_lines_enriched') }}
    group by asset_id, cost_element, cost_category
),

asset_total as (
    select asset_id, sum(amount) as asset_total_amount
    from {{ ref('int_finance__cost_lines_enriched') }}
    group by asset_id
)

select
    cost_agg.asset_id,
    da.equipment_type,
    da.plant_code,
    da.criticality,
    cost_agg.cost_element,
    cost_agg.cost_category,
    cost_agg.n_cost_lines,
    cost_agg.total_amount,
    coalesce(cost_agg.amount_preventive, 0) as amount_preventive,
    coalesce(cost_agg.amount_predictive, 0) as amount_predictive,
    coalesce(cost_agg.amount_corrective, 0) as amount_corrective,
    coalesce(cost_agg.amount_breakdown, 0) as amount_breakdown,
    -- Participacao do elemento no custo total do ativo. Guardado contra
    -- divisao por zero mesmo sendo improvavel (um ativo sem custo nenhum
    -- simplesmente nao aparece aqui).
    case
        when asset_total.asset_total_amount > 0
            then 100.0 * cost_agg.total_amount / asset_total.asset_total_amount
    end as pct_of_asset_cost
from cost_agg
join asset_total on cost_agg.asset_id = asset_total.asset_id
left join {{ ref('dim_asset') }} da on cost_agg.asset_id = da.asset_id
