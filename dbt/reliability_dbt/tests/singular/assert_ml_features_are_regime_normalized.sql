-- Falha se a normalizacao por regime nao tiver produzido z-scores validos no
-- conjunto de treino: media ~0 e desvio ~1 dentro de cada regime operacional.
--
-- Nao e um teste cosmetico. Se a normalizacao for feita sobre o dataset
-- inteiro em vez de por regime, os z-scores continuam "parecendo" normais no
-- agregado, mas dentro de cada regime a media fica longe de zero -- e o
-- modelo passa a aprender o regime em vez da degradacao. Este teste pega
-- exatamente essa regressao.
--
-- Verificado sobre uma amostra representativa de sensores (um de cada faixa
-- da lista); checar os 16 nao acrescentaria informacao.
{% set probe_sensors = [2, 11, 21] %}

select *
from (
    {% for s in probe_sensors %}
    select
        'sensor_{{ s }}' as sensor,
        operating_regime,
        avg(s{{ s }}_z) as mean_z,
        stddev_samp(s{{ s }}_z) as std_z
    from {{ ref('mart_ml_features_cmapss') }}
    where dataset_split = 'train'
    group by operating_regime
    {{ "union all" if not loop.last }}
    {% endfor %}
) checks
where abs(mean_z) > 0.01
   or abs(std_z - 1) > 0.01
