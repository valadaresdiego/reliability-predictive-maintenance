-- Falha se mart_ml_features_cmapss deixar de ser 1:1 com a telemetria real.
--
-- Este e o teste de linhagem da Fase 3. A plataforma tem dois tipos de dado
-- convivendo: telemetria real do C-MAPSS e historico de manutencao sintetico
-- (asset_lifecycle_runs e derivados, ver docs/adr/0005). Treinar um modelo
-- sobre o segundo produziria um resultado sem sentido -- e o vazamento seria
-- silencioso, porque o modelo simplesmente ficaria "bom demais".
--
-- Um join acidental com qualquer tabela sintetica de grao diferente mudaria a
-- contagem de linhas (fan-out) ou a perderia (filtro). Comparar a contagem
-- exata com stg_cmapss__cycles transforma isso em falha de build.
with feature_count as (
    select count(*) as n, count(distinct cycle_id) as n_distinct
    from {{ ref('mart_ml_features_cmapss') }}
),

telemetry_count as (
    select count(*) as n
    from {{ ref('stg_cmapss__cycles') }}
)

select
    feature_count.n as n_features,
    feature_count.n_distinct as n_features_distinct,
    telemetry_count.n as n_telemetry
from feature_count, telemetry_count
where feature_count.n != telemetry_count.n
   or feature_count.n_distinct != telemetry_count.n
