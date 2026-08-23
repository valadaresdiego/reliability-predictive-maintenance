"""Razoes de confiabilidade recalculadas a partir de somas brutas.

Espelha `dbt/reliability_dbt/macros/reliability_metrics.sql`. A duplicacao e
deliberada e tem um motivo estreito: o dbt calcula a razao no grao do ativo, e
o painel precisa da razao no grao que o usuario filtrou (uma planta, um tipo de
equipamento, a frota inteira). Nao da para chegar la somando ou tirando media
das razoes ja calculadas -- **elas nao sao aditivas**.

O erro concreto que isto evita: a media de `mtbf_days` entre ativos NAO e o
MTBF do conjunto. Um ativo com 1000 dias e 1 falha (MTBF 1000) e outro com 10
dias e 10 falhas (MTBF 1) dao media 500,5; o MTBF real do par e
(1000+10)/(1+10) = 91,8. A diferenca e de uma ordem de grandeza, e aparece sem
nenhum aviso.

Por isso as colunas de razao do mart existem para leitura por ativo, e o painel
sempre reagrega a partir de `total_uptime_days`, `n_failures_total` e afins.

Todas as funcoes devolvem None quando o denominador e zero ou nulo: um ativo
sem falha registrada nao tem MTBF "igual a zero", tem MTBF indefinido, e
tratar os dois como a mesma coisa contamina qualquer media adiante.
"""

from __future__ import annotations

HORAS_POR_DIA = 24.0
DIAS_POR_ANO = 365.0


def _divisao_segura(numerador: float | None, denominador: float | None) -> float | None:
    if numerador is None or denominador is None:
        return None
    if denominador <= 0:
        return None
    return float(numerador) / float(denominador)


def mtbf_days(total_uptime_days: float | None, n_failures: float | None) -> float | None:
    """Tempo medio entre falhas, em dias."""
    return _divisao_segura(total_uptime_days, n_failures)


def mttr_hours(total_downtime_hours: float | None, n_repairs: float | None) -> float | None:
    """Tempo medio de reparo, em horas."""
    return _divisao_segura(total_downtime_hours, n_repairs)


def availability_pct(downtime_hours: float | None, n_days: float | None) -> float | None:
    """Fracao do tempo de calendario em que o ativo NAO esteve parado.

    Usa o downtime reportado na producao diaria (qualquer tipo de ordem), nao
    so o corretivo: parada programada tambem indisponibiliza.
    """
    fracao = _divisao_segura(downtime_hours, (n_days or 0) * HORAS_POR_DIA)
    if fracao is None:
        return None
    return 100.0 * (1.0 - fracao)


def cost_per_downtime_hour(
    total_cost_corrective: float | None, total_downtime_hours_corrective: float | None
) -> float | None:
    """Custo por hora de parada.

    Numerador e denominador saem da mesma populacao de ordens. Ressalva que
    vale repetir: o mart usa custo de *breakdown* no numerador, e aqui usa
    corretivo, porque `total_cost_breakdown` nao e exposto como coluna. Hoje
    coincidem, porque o gerador marca `breakdown_indicator=true` em toda
    corretiva. Uma corretiva nao-emergencial faria esta medida superestimar --
    a mesma ressalva documentada na medida DAX equivalente.
    """
    return _divisao_segura(total_cost_corrective, total_downtime_hours_corrective)


def failure_rate_per_year(n_failures: float | None, total_uptime_days: float | None) -> float | None:
    """Falhas por ano de operacao."""
    return _divisao_segura(n_failures, _divisao_segura(total_uptime_days, DIAS_POR_ANO))


def corrective_cost_share_pct(total_cost_corrective: float | None, total_cost: float | None) -> float | None:
    """Quanto do custo total foi reativo. Alto = manutencao apagando incendio."""
    fracao = _divisao_segura(total_cost_corrective, total_cost)
    return None if fracao is None else 100.0 * fracao
