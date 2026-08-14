{#
    Regras de risco e priorizacao de manutencao.

    Vivem em macro pelo mesmo motivo das formulas de KPI: sao regra de negocio,
    nao detalhe de um modelo. Se um dia a faixa de risco mudar, ela muda em um
    lugar so -- e a definicao fica versionada e revisavel em vez de enterrada
    dentro de um select.
#}

{% macro rul_risk_band(predicted_rul, anomaly_alarm) %}
{#
    Faixa de risco a partir do RUL previsto, ESCALADA quando ha alarme de
    anomalia ativo.

    A escalada e o ponto principal, e a razao de os dois modelos coexistirem.
    Eles respondem perguntas diferentes: o RUL estima quanto falta, o detector
    diz que o comportamento mudou agora. Quando o detector dispara e o RUL
    ainda esta alto, os dois DISCORDAM -- e e exatamente esse ativo que merece
    inspecao, porque uma das duas leituras esta errada e nao se sabe qual.
    Ignorar o alarme por confiar no numero seria descartar a informacao mais
    barata que se tem.

    Os limiares de 30 / 60 / 125 nao sao arbitrarios: 125 e o teto do alvo de
    treino (ADR 0006), acima do qual o modelo nao distingue nada -- entao virar
    "baixo" ali e reconhecer o limite do proprio modelo, nao afirmar saude.
#}
    case
        when {{ predicted_rul }} is null then 'sem_previsao'
        when {{ predicted_rul }} < 30 then 'critico'
        when {{ predicted_rul }} < 60 then case when {{ anomaly_alarm }} then 'critico' else 'alto' end
        when {{ predicted_rul }} < 125 then case when {{ anomaly_alarm }} then 'alto' else 'medio' end
        else case when {{ anomaly_alarm }} then 'medio' else 'baixo' end
    end
{%- endmacro %}


{% macro maintenance_priority_tier(risk_band, criticality) %}
{#
    Matriz de risco classica da engenharia de confiabilidade: probabilidade
    (aqui, a faixa de risco do modelo) contra consequencia (a criticidade do
    ativo, que ja vem do cadastro).

    Escolhida deliberadamente no lugar de um score composto com pesos. Um
    "indice de prioridade" que multiplica RUL por criticidade por custo produz
    um numero que ninguem consegue contestar nem explicar em reuniao -- os
    pesos seriam invencao. A matriz e discutivel celula a celula com o time de
    manutencao, que e o que se quer de uma regra de priorizacao.

                     | high | medium | low
        critico      |  P1  |   P1   |  P2
        alto         |  P1  |   P2   |  P3
        medio        |  P2  |   P3   |  P4
        baixo        |  P3  |   P4   |  P4
#}
    case
        when {{ risk_band }} = 'sem_previsao' then 'P4'
        when {{ risk_band }} = 'critico' then case when {{ criticality }} = 'low' then 'P2' else 'P1' end
        when {{ risk_band }} = 'alto' then
            case {{ criticality }} when 'high' then 'P1' when 'medium' then 'P2' else 'P3' end
        when {{ risk_band }} = 'medio' then
            case {{ criticality }} when 'high' then 'P2' when 'medium' then 'P3' else 'P4' end
        else case when {{ criticality }} = 'high' then 'P3' else 'P4' end
    end
{%- endmacro %}
