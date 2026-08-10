{#
    Fonte unica de verdade das formulas de KPI de confiabilidade.

    Antes destas macros as 5 razoes estavam duplicadas caractere a caractere
    entre mart_reliability_by_asset e mart_reliability_by_segment (e
    availability_pct aparecia uma terceira vez, sem guarda, no mart mensal).
    Isso significava que redefinir MTBF exigia editar o mesmo CASE em varios
    arquivos, com risco de divergirem silenciosamente -- os testes de
    reconciliacao so pegariam parte disso.

    Todas as macros retornam NULL (em vez de erro ou zero) quando o
    denominador e zero ou nulo: um ativo sem falha registrada nao tem MTBF
    "igual a zero", tem MTBF indefinido, e a distincao importa na hora de
    calcular medias no BI.
#}

{% macro mtbf_days(total_uptime_days, n_failures) %}
    case
        when coalesce({{ n_failures }}, 0) > 0
            then {{ total_uptime_days }} / {{ n_failures }}
    end
{%- endmacro %}


{% macro mttr_hours(total_downtime_hours, n_repairs) %}
    case
        when coalesce({{ n_repairs }}, 0) > 0
            then {{ total_downtime_hours }} / {{ n_repairs }}
    end
{%- endmacro %}


{#
    Disponibilidade = fracao do tempo de calendario em que o ativo NAO esteve
    parado. Usa o downtime reportado na producao diaria (qualquer tipo de
    ordem), nao so o corretivo -- parada programada tambem indisponibiliza.
#}
{% macro availability_pct(downtime_hours, n_days) %}
    case
        when coalesce({{ n_days }}, 0) > 0
            then 100.0 * (1 - ({{ downtime_hours }} / ({{ n_days }} * 24.0)))
    end
{%- endmacro %}


{#
    Numerador e denominador DEVEM vir da mesma populacao de ordens (breakdown).
    Antes o numerador somava todas as corretivas e o denominador so as de
    breakdown; hoje coincidem porque o gerador marca breakdown_indicator=true
    em toda corretiva, mas bastaria uma corretiva nao-emergencial para o
    indicador passar a mentir.
#}
{% macro cost_per_downtime_hour(total_cost_breakdown, total_downtime_hours_breakdown) %}
    case
        when coalesce({{ total_downtime_hours_breakdown }}, 0) > 0
            then {{ total_cost_breakdown }} / {{ total_downtime_hours_breakdown }}
    end
{%- endmacro %}


{% macro failure_rate_per_year(n_failures, total_uptime_days) %}
    case
        when coalesce({{ total_uptime_days }}, 0) > 0
            then {{ n_failures }} / ({{ total_uptime_days }} / 365.0)
    end
{%- endmacro %}
