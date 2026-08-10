-- Falha se n_failures_total do mart nao bater com o numero de falhas esperado
-- pelo ciclo de vida do ativo. Mesma regra de
-- assert_breakdown_order_count_matches_lifecycle (que a verifica na camada
-- staging), aqui verificada na camada mart.
select
    m.asset_id,
    m.n_failures_total,
    {{ expected_failure_count('da.n_historical_failures', 'da.cmapss_dataset_split') }} as expected
from {{ ref('mart_reliability_by_asset') }} m
join {{ ref('dim_asset') }} da on m.asset_id = da.asset_id
where m.n_failures_total
    != {{ expected_failure_count('da.n_historical_failures', 'da.cmapss_dataset_split') }}
