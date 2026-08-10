{#
    Numero de falhas esperado para um ativo: os ciclos historicos sinteticos
    (n_historical_failures) mais o ciclo atual, que so termina em falha se o
    ativo veio do split `train` do C-MAPSS -- as unidades `test` sao truncadas
    antes da falha (ciclo censurado), por isso nao contam.

    Regra usada por dois testes singulares (na camada staging e na camada
    mart). Estava duplicada nos dois arquivos, com a duplicacao admitida em
    comentario.
#}
{% macro expected_failure_count(n_historical_failures, dataset_split) %}
    {{ n_historical_failures }} + case when {{ dataset_split }} = 'train' then 1 else 0 end
{%- endmacro %}
