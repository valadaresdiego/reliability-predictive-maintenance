-- Estado de saude e prioridade de manutencao por ativo em operacao.
--
-- E o modelo onde as tres fases finalmente se encontram, e a razao de ele
-- existir: sozinha, nenhuma delas responde a pergunta que abre o README --
-- "quais acoes de manutencao devem ser priorizadas para reduzir paradas nao
-- programadas?".
--
--   Fase 3 (aqui, via ml.asset_scores) da o RISCO: quanto falta, algo mudou,
--                                       que tipo de degradacao.
--   Fase 2 (marts de confiabilidade)   da a CONSEQUENCIA: quanto custa, quanto
--                                       tempo para, quao critico e o ativo.
--
-- Priorizar exige as duas. Um ativo prestes a falhar e de baixa criticidade
-- nao disputa a mesma vaga na oficina que um ativo com folga e criticidade
-- alta -- e nenhum dos dois marts anteriores conseguia dizer isso.
--
-- GRAO: um registro por ativo EM OPERACAO. Sao os do split `test` do C-MAPSS,
-- cujas series sao truncadas em um ponto arbitrario, ou seja motores que ainda
-- rodam e cujo RUL verdadeiro nao e observavel. Os ativos do split `train`
-- rodaram ate a falha: sao historico, e por isso nao aparecem aqui. O inner
-- join com as predicoes torna esse recorte explicito em vez de deixar metade
-- da frota com colunas nulas sem explicacao.

with scores as (
    select * from {{ ref('stg_ml__asset_scores') }}
),

asset as (
    select * from {{ ref('dim_asset') }}
),

reliability as (
    select * from {{ ref('mart_reliability_by_asset') }}
),

assessed as (
    select
        s.asset_id,
        a.equipment_type,
        a.plant_code,
        a.functional_location,
        a.criticality,

        -- Risco (Fase 3)
        s.scored_at_cycle,
        s.predicted_rul,
        s.anomaly_alarm,
        s.anomaly_alarm_cycle,
        s.cycles_since_alarm,
        s.fault_mode_cluster,
        s.fault_mode_deviation,
        {{ rul_risk_band('s.predicted_rul', 's.anomaly_alarm') }} as risk_band,

        -- Consequencia (Fase 2)
        r.mtbf_days,
        r.mttr_hours,
        r.availability_pct,
        r.failure_rate_per_year,
        r.n_failures_total,
        r.total_cost,
        r.cost_per_downtime_hour,
        r.total_production_lost,

        -- Proveniencia: sem isto uma predicao no painel nao e auditavel, e
        -- nao ha como saber qual versao do modelo a produziu quando ela
        -- estiver errada.
        s.rul_model_name,
        s.rul_model_version,
        s.scored_at
    from scores s
    inner join asset a on s.asset_id = a.asset_id
    left join reliability r on s.asset_id = r.asset_id
),

prioritized as (
    select
        *,
        {{ maintenance_priority_tier('risk_band', 'criticality') }} as priority_tier
    from assessed
)

select
    *,
    -- Fila de trabalho pronta para consumo: dentro do mesmo nivel de
    -- prioridade, quem tem menos vida restante vem primeiro. Materializado
    -- como coluna para que o Power BI e a API leiam a MESMA ordem -- se cada
    -- consumidor ordenasse por conta propria, duas telas mostrariam filas
    -- diferentes para o mesmo dia.
    row_number() over (
        order by priority_tier, predicted_rul asc, total_cost desc
    ) as priority_rank
from prioritized
