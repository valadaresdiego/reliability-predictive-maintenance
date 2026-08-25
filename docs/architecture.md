# Arquitetura da Plataforma

## Visão geral em 5 fases

| Fase | Pilar | Escopo |
|---|---|---|
| 1 | Engenharia de Dados | Ingestão do C-MAPSS + geração de dados sintéticos (6 datasets, incl. histórico multi-falha) + modelagem dbt (staging/intermediate/marts mínimas) + orquestração Airflow. |
| 2 | Analytics de Confiabilidade | Marts dbt de KPIs: MTBF, MTTR, disponibilidade, taxa de falha, custo por hora de parada, por ativo/segmento/mês, e breakdown de custo por elemento FI/CO. |
| 3 | Ciência de Dados | Predição de RUL sobre as séries de sensores: features em dbt, treino em `engineering/ml/`, rastreamento e registro no MLflow. Ver [phase3-ml.md](phase3-ml.md). |
| 4 | Disponibilização | Painel Streamlit (camada principal), relatório Power BI, API de predição, registro de modelos versionados. Ver [phase4-serving.md](phase4-serving.md). |
| 5 | IA Generativa | Copiloto de manutenção sobre os marts, em modelo aberto (Ollama local ou Groq). Ferramentas em vez de SQL gerado, e verificação mecânica de que todo número citado veio de uma consulta. Sem RAG — ver [phase5-copilot.md](phase5-copilot.md). **Fase atual.** |

Cada fase consome exclusivamente os artefatos publicados pela fase anterior (marts dbt, modelos versionados) — nunca lê diretamente o schema `raw` de outra fase.

## Fase 1 — Engenharia de Dados

### Fluxo de dados

```
NASA C-MAPSS (.txt)  ──┐
                        ├──> engineering/ (Python) ──> Supabase.raw.* ──> dbt (staging → intermediate → marts) ──> marts (smoke test)
Geradores sintéticos ──┘                                                        ▲
                                                                    orquestrado por Airflow (Docker Compose)
```

### Camadas do banco (Supabase/Postgres)

- **`raw`** — landing zone. Carga Python, tipagem básica, sem lógica de negócio. Tratada como `source()` pelo dbt.
- **`staging` / `intermediate` / `marts`** — território exclusivo do dbt. Nunca escrevem de volta em `raw`.

### Correlação entre C-MAPSS e dados sintéticos

O C-MAPSS não tem ordens de manutenção — cada `unit_number` é mapeada 1:1 para um ativo sintético (`asset_master`), e os eventos de degradação/falha reais das séries de sensores (ciclo de início de anomalia, ciclo de falha `max_cycle`) disparam determinística e proporcionalmente a geração dos demais datasets (logs, ordens, produção, custos). Ver regras completas em [docs/data-dictionary/](data-dictionary/) e `engineering/synthetic/rules_config.yaml`.

**Histórico multi-ciclo**: cada ativo não tem só 1 falha — tem um **histórico de vida** com `n_historical_failures` ciclos falha→reparo sintéticos (sorteados por criticidade, ver `raw.asset_lifecycle_runs`) antes do **ciclo atual**, que é o único ancorado 1:1 no C-MAPSS. Isso existe para que MTBF/MTTR na Fase 2 sejam médias estatisticamente reais (não uma "média" de 1 amostra). Os ciclos históricos não têm série de sensores associada — só existem no histórico de manutenção sintético (`data_source='synthetic_history'`), enquanto `raw.cmapss_cycles`/`raw.cmapss_rul` permanecem **intocados**, reservados para a Fase 3 (predição de falha/RUL). Essa separação é deliberada e sinalizada explicitamente (`asset_lifecycle_runs.data_source`, `cmapss_cycle`/`cmapss_cycle_reference` nulos em eventos históricos) para nunca confundir dado sintético de manutenção com dado real de telemetria.

### Por que essa separação de schemas

Mantém a landing zone auditável e reproduzível independente de mudanças de modelagem no dbt, e permite que o Airflow trate ingestão (Python) e transformação (dbt) como estágios distintos e testáveis isoladamente.
