-- O mart precisa cobrir EXATAMENTE os ativos em operacao -- nem mais, nem menos.
--
-- Dois modos de falha silenciosa que este teste pega:
--
-- 1. Um ativo em operacao que some do mart. O join com dim_asset e inner, e
--    uma predicao para asset_id inexistente sumiria sem erro. Na pratica isso
--    seria uma turbina que a manutencao simplesmente nao veria no painel --
--    pior do que um erro, porque ninguem procura o que nao sabe que falta.
--
-- 2. Um ativo do split `train` aparecendo aqui. Seria historico se passando
--    por frota, e o painel mostraria como "prestes a falhar" um motor que ja
--    falhou ha tempos.

with operating_fleet as (
    select asset_id
    from {{ ref('dim_asset') }}
    where cmapss_dataset_split = 'test'
),

health as (
    select asset_id from {{ ref('mart_asset_health') }}
)

select 'ausente_do_mart' as problem, asset_id from operating_fleet
where asset_id not in (select asset_id from health)

union all

select 'nao_esta_em_operacao' as problem, asset_id from health
where asset_id not in (select asset_id from operating_fleet)
