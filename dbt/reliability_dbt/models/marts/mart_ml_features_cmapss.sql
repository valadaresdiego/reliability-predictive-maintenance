{#
    Camada de features da Fase 3 (predicao de RUL), construida em dbt e nao em
    pandas: assim a definicao de feature fica versionada, testada e documentada
    junto com o resto do warehouse, e o codigo Python de treino so le uma
    tabela. Tambem evita a divergencia classica entre a feature de treino e a
    de inferencia, ja que as duas saem daqui.

    Grao: (unit_number, dataset_split, time_in_cycles) -- uma linha por ciclo,
    igual ao stg_cmapss__cycles.

    LINHAGEM: usa exclusivamente telemetria real do C-MAPSS. Nenhuma coluna
    deriva de asset_lifecycle_runs, maintenance_logs ou maintenance_orders --
    esses sao historico de manutencao sintetico e contamina-los aqui invalidaria
    o modelo. Ver docs/adr/0005-synthetic-failure-history.md.
#}
{% set sensors = var('cmapss_informative_sensors') %}
{% set window = var('cmapss_rolling_window') %}
{% set rul_cap = var('cmapss_rul_cap') %}

with base as (
    select
        c.cycle_id,
        c.unit_number,
        c.dataset_split,
        c.time_in_cycles,
        c.op_setting_1,
        c.op_setting_2,
        c.op_setting_3,
        {% for s in sensors -%}
        c.sensor_{{ '%02d' % s }},
        {% endfor -%}
        e.asset_id,
        e.cycles_to_failure_estimate
    from {{ ref('stg_cmapss__cycles') }} c
    inner join {{ ref('int_cmapss__cycles_enriched') }} e on c.cycle_id = e.cycle_id
),

-- O FD004 opera em 6 regimes discretos. O mesmo sensor tem escalas
-- completamente diferentes entre regimes, entao sem normalizar POR REGIME o
-- modelo aprende a identificar o regime em vez da degradacao -- e o erro
-- classico neste dataset. Arredondar os op_settings colapsa o ruido de ponto
-- flutuante nos 6 grupos reais.
regime_assigned as (
    select
        *,
        round(op_setting_1::numeric, 0)::text || '|'
            || round(op_setting_2::numeric, 2)::text || '|'
            || round(op_setting_3::numeric, 0)::text as operating_regime
    from base
),

-- Estatisticas calculadas SO sobre as unidades de treino. Usar o conjunto
-- inteiro faria as medias carregarem informacao do teste (vazamento
-- transdutivo), e a mesma estatistica precisa valer na inferencia, quando o
-- teste ainda nao existe.
regime_stats as (
    select
        operating_regime,
        {% for s in sensors -%}
        avg(sensor_{{ '%02d' % s }}) as mean_s{{ s }},
        coalesce(nullif(stddev_samp(sensor_{{ '%02d' % s }}), 0), 1) as std_s{{ s }}{{ "," if not loop.last }}
        {% endfor %}
    from regime_assigned
    where dataset_split = 'train'
    group by operating_regime
),

-- Fallback para regime nunca visto no treino. Sem isto o join com
-- regime_stats teria de ser interno e descartaria essas linhas EM SILENCIO --
-- em inferencia isso vira "o motor sumiu do batch" em vez de uma previsao.
-- Um regime desconhecido e legitimamente fora da distribuicao, entao a linha
-- e normalizada pela estatistica global do treino e marcada em
-- is_unseen_regime, para que o consumidor decida o que fazer.
global_stats as (
    select
        {% for s in sensors -%}
        avg(sensor_{{ '%02d' % s }}) as g_mean_s{{ s }},
        coalesce(nullif(stddev_samp(sensor_{{ '%02d' % s }}), 0), 1) as g_std_s{{ s }}{{ "," if not loop.last }}
        {% endfor %}
    from regime_assigned
    where dataset_split = 'train'
),

normalized as (
    select
        r.cycle_id,
        r.unit_number,
        r.dataset_split,
        r.time_in_cycles,
        r.asset_id,
        r.operating_regime,
        r.cycles_to_failure_estimate,
        (st.operating_regime is null) as is_unseen_regime,
        {% for s in sensors -%}
        (r.sensor_{{ '%02d' % s }} - coalesce(st.mean_s{{ s }}, g.g_mean_s{{ s }}))
            / coalesce(st.std_s{{ s }}, g.g_std_s{{ s }}) as s{{ s }}_z{{ "," if not loop.last }}
        {% endfor %}
    from regime_assigned r
    left join regime_stats st on r.operating_regime = st.operating_regime
    cross join global_stats g
),

-- Estatisticas moveis por unidade: o sinal de degradacao esta na TENDENCIA do
-- sensor, nao no valor instantaneo (que e dominado por ruido). A janela e
-- estritamente causal (rows between N preceding and current row) -- nenhuma
-- feature enxerga o futuro do proprio motor.
windowed as (
    select
        *,
        {% for s in sensors -%}
        avg(s{{ s }}_z) over (
            partition by unit_number, dataset_split
            order by time_in_cycles
            rows between {{ window - 1 }} preceding and current row
        ) as s{{ s }}_roll_mean,
        coalesce(stddev_samp(s{{ s }}_z) over (
            partition by unit_number, dataset_split
            order by time_in_cycles
            rows between {{ window - 1 }} preceding and current row
        ), 0) as s{{ s }}_roll_std{{ "," if not loop.last }}
        {% endfor %}
    from normalized
)

select
    cycle_id,
    unit_number,
    dataset_split,
    asset_id,
    operating_regime,
    is_unseen_regime,
    time_in_cycles,
    cycles_to_failure_estimate as rul_raw,
    least(cycles_to_failure_estimate, {{ rul_cap }}) as rul_capped,
    {% for s in sensors -%}
    s{{ s }}_z,
    s{{ s }}_roll_mean,
    s{{ s }}_roll_std{{ "," if not loop.last }}
    {% endfor %}
from windowed
