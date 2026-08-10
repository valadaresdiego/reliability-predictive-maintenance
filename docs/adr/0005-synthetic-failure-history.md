# 0005 — Histórico multi-falha sintético, separado da telemetria real

**Status:** Aceita

## Contexto

Cada `unit_number` do C-MAPSS mapeia 1:1 para um ativo sintético. Na primeira
versão, cada ativo `train` tinha **exatamente uma** falha registrada. Isso torna
MTBF e MTTR por ativo estatisticamente vazios: a "média" de uma amostra não é
uma média, e qualquer segmentação por planta ou criticidade herda o problema.

Duas saídas foram consideradas:

1. **Trocar o dataset público.** Rejeitada: o C-MAPSS FD004 é o benchmark padrão
   da literatura para RUL, e a Fase 3 depende disso para que os resultados sejam
   comparáveis.
2. **Gerar histórico de manutenção anterior à janela monitorada.** Aceita.

O risco da opção 2 é contaminar o treino da Fase 3 com dados inventados.

## Decisão

Cada ativo passa a ter `n_historical_failures` ciclos falha→reparo sintéticos
(sorteados por criticidade: `high` 3–5, `medium` 2–3, `low` 1–2) **antes** do
ciclo atual, que continua ancorado 1:1 no C-MAPSS. `install_date` é recalculado
retroativamente a partir da soma dos ciclos históricos.

A separação é explícita nos dados, não apenas na documentação:

- `raw.asset_lifecycle_runs.data_source` ∈ {`synthetic_history`,
  `cmapss_anchored`};
- `maintenance_logs.cmapss_cycle` e `maintenance_orders.cmapss_cycle_reference`
  são **NULL** em ciclos históricos — só o ciclo atual tem telemetria real
  associada;
- `raw.cmapss_cycles` e `raw.cmapss_rul` permanecem **intocados**.

`engineering/validation/referential_checks.py` verifica essas invariantes, e o
teste singular `assert_breakdown_order_count_matches_lifecycle` as verifica no
warehouse.

## Consequências

- MTBF/MTTR por ativo passam a ter base amostral real (2 a 6 falhas por ativo).
- A Fase 3 treina **apenas** sobre `raw.cmapss_cycles`/`raw.cmapss_rul`. Nenhuma
  feature pode derivar de `asset_lifecycle_runs` — a flag `data_source` existe
  para tornar essa auditoria trivial.
- Os ciclos históricos não têm série de sensores. Isso é fiel a um cenário real
  (histórico de manutenção no SAP é muito mais antigo que a instrumentação IoT),
  mas significa que eles nunca poderão alimentar um modelo de degradação.
- Ativos do split `test` têm o ciclo atual **censurado** (`is_censored = true`,
  sem `failure_date`), e por convenção de confiabilidade esse ciclo não entra no
  cálculo de MTBF.
