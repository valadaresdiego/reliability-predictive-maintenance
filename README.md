# Plataforma de Dados para Manutenção Preditiva — Óleo & Gás

[![Python](https://github.com/valadaresdiego/reliability-predictive-maintenance/actions/workflows/python.yml/badge.svg)](https://github.com/valadaresdiego/reliability-predictive-maintenance/actions/workflows/python.yml)
[![dbt](https://github.com/valadaresdiego/reliability-predictive-maintenance/actions/workflows/dbt.yml/badge.svg)](https://github.com/valadaresdiego/reliability-predictive-maintenance/actions/workflows/dbt.yml)

Projeto de portfólio que simula, de ponta a ponta, uma plataforma de dados industrial para manutenção preditiva — como seria construída por uma equipe de Engenharia de Dados, Analytics e Ciência de Dados em uma empresa de óleo e gás.

Mais do que um modelo de Machine Learning, o objetivo é demonstrar a capacidade de projetar e implementar uma solução completa: ingestão, modelagem dimensional, indicadores de confiabilidade, predição de falhas, disponibilização de insights e um copiloto de IA generativa.

## Perguntas de negócio que a plataforma responde

- Quais ativos apresentam maior risco de falha?
- Quando uma falha provavelmente ocorrerá?
- Qual é a vida útil restante (RUL) de cada equipamento?
- Quais equipamentos apresentam pior desempenho em confiabilidade?
- Quanto as falhas estão custando para a operação?
- Quais ações de manutenção devem ser priorizadas para reduzir paradas não programadas?

## Os 5 pilares

1. **Engenharia de Dados** — pipelines de ingestão, transformação e modelagem (Python, Supabase/Postgres, dbt, Airflow).
2. **Analytics de Confiabilidade** — MTBF, MTTR, disponibilidade, taxa de falha, custos.
3. **Ciência de Dados** — predição de RUL, detecção de anomalia e agrupamento de modos de falha sobre as séries de sensores. *(ver [docs/phase3-ml.md](docs/phase3-ml.md) e [docs/phase3-anomaly.md](docs/phase3-anomaly.md))*
4. **Disponibilização** — `mart_asset_health` (fila de manutenção priorizada), API de consulta e predição, registry compartilhado do MLflow, painel Streamlit e relatório Power BI. *(ver [docs/phase4-serving.md](docs/phase4-serving.md))*
5. **IA Generativa** — copiloto de manutenção: pergunta em linguagem natural respondida com ferramentas sobre os marts, rodando em modelo aberto (Ollama local ou Groq). **Sem RAG, e a razão está documentada** — as notas de manutenção têm 51.702 registros e apenas 4 descrições distintas. A garantia central é outra: todo número da resposta é verificado mecanicamente contra os resultados das ferramentas. *(Fase atual — ver [docs/phase5-copilot.md](docs/phase5-copilot.md))*

## Resultados

Números medidos, não estimados. Cada um é reprodutível pelo comando ao lado.

| | Resultado | Como reproduzir |
|---|---|---|
| **Predição de RUL** | RMSE **28,43** e score C-MAPSS **5.798** no split de teste oficial — contra 54,90 e 189.683 do baseline (**33× melhor** no score assimétrico) | `make train-rul` |
| **Modelo promovido** | `catboost`, escolhido por CV e **não** pelo teste; o `lstm` pontua melhor (RMSE 27,01) e foi barrado por não ser servível — dívida registrada em [ADR 0008](docs/adr/0008-restricao-de-servibilidade.md) | [docs/ml-results/](docs/ml-results/) |
| **Copiloto — ferramenta certa** | **91,7 – 100%** (Groq) · 80% (local) | `make eval-copilot` |
| **Copiloto — números com origem verificada** | **85,0 – 91,7%** (Groq) · 80% (local) | idem |
| **Copiloto — número certo no rótulo certo** | **85,7 – 89,5%** (Groq) · 84,2% (local) | idem |
| **Qualidade** | 310 testes offline + 161 testes dbt, CI verde nos dois workflows | `make test` / `make dbt-build` |

O copiloto aparece como **faixa de 3 repetições** porque a Groq não é
determinística nem com temperatura 0. Uma rodada de 20 perguntas não é um
número, e apresentá-la como se fosse seria o mesmo erro que a verificação de
aterramento existe para detectar. O raciocínio completo, com as ressalvas, está
em [docs/phase5-copilot.md](docs/phase5-copilot.md).

## Fontes de dados

| # | Fonte | Origem |
|---|---|---|
| 1 | NASA C-MAPSS (FD004) — séries de sensores de degradação | Dataset público, ver [data/raw/cmapss/README.md](data/raw/cmapss/README.md) |
| 2 | Logs de Manutenção | Sintético, correlacionado aos eventos de falha do C-MAPSS |
| 3 | Cadastro de Ativos | Sintético, estilo SAP S/4HANA (módulo PM) |
| 4 | Produção | Sintético |
| 5 | Dados Financeiros de Custos de Manutenção | Sintético, estilo SAP FI/CO |
| 6 | Ordens de Serviço de Manutenção | Sintético, estilo SAP S/4HANA (módulo PM) |
| 7 | Ciclos de Vida do Ativo (histórico multi-falha) | Sintético, fonte de MTBF/MTTR reais por ativo |

Detalhes de schema e regras de geração em [docs/data-dictionary/](docs/data-dictionary/).

## Stack

Python · PostgreSQL (Supabase) · dbt · Apache Airflow (Docker Compose) · MLflow ·
FastAPI · Streamlit · Ollama / Groq (modelo aberto, via cliente OpenAI-compatível) ·
Power BI (PBIP)

## Setup

1. Crie um projeto no [Supabase](https://supabase.com) e copie a connection string (pooler em modo **session**, porta 5432 — não usar o pooler em modo transaction).
2. Copie `.env.example` para `.env` e preencha `DATABASE_URL` (+ as variáveis `SUPABASE_DB_*` usadas pelo dbt).
3. `pip install -e ".[dev]"`
4. Baixe os arquivos do C-MAPSS FD004 seguindo [data/raw/cmapss/README.md](data/raw/cmapss/README.md).
5. `make ingest-cmapss && make synth && make validate`
6. `make dbt-build` (ver [dbt/README.md](dbt/README.md))
7. `cd airflow && docker compose up -d --build` (ver [airflow/README.md](airflow/README.md))
8. `make dashboard` — abre o painel em `localhost:8501`, com a fila priorizada, os KPIs e o copiloto.

Para o copiloto responder, basta **um** provedor de modelo aberto: `ollama pull qwen2.5:14b`
(local, sem chave) ou `GROQ_API_KEY=...` no `.env` (nuvem, camada gratuita). Com os dois
disponíveis a página deixa escolher — a troca muda latência **e** se o dado de operação
sai da rede.

## Qualidade

| Comando | O que roda |
|---|---|
| `make lint` | ruff sobre `engineering/`, `tests/`, `airflow/dags/` |
| `make test` | pytest — roda offline, sem banco, com fixtures versionadas |
| `make dbt-build` | todos os modelos dbt + testes genéricos e singulares |
| `make dbt-freshness` | freshness das sources em `raw` |
| `make train-rul` | treina os modelos de RUL e regenera [docs/ml-results/](docs/ml-results/) |
| `make detect-anomalies` | avalia os detectores de anomalia e regenera o relatório |
| `make cluster-fault-modes` | agrupa as assinaturas de degradação e regenera o relatório |
| `make score-fleet` | pontua a frota em operação e grava em `ml.asset_scores` |
| `make api` | sobe a API de consulta e predição (uvicorn, `/docs` para o Swagger) |
| `make dashboard` | sobe o painel Streamlit (fila, confiabilidade, custos, copiloto) |
| `make eval-copilot` | avalia o copiloto: 20 perguntas com resposta esperada, 3 repetições |

O CI ([.github/workflows/](.github/workflows/)) usa path filters: mudança em
`dbt/` roda o workflow do dbt, mudança em `engineering/` roda os dois. O
workflow do dbt sobe um `postgres:16` efêmero e reproduz o pipeline inteiro
(ingestão → geração sintética → validação → `dbt build`) sem tocar o Supabase e
sem precisar de nenhum secret.

## Documentação

- [docs/architecture.md](docs/architecture.md) — visão das 5 fases e fluxo de dados
- [docs/data-dictionary/](docs/data-dictionary/) — schema e regras de geração de cada dataset
- [docs/phase3-ml.md](docs/phase3-ml.md) — Fase 3: features, protocolo de avaliação e limitações do modelo de RUL
- [docs/phase3-anomaly.md](docs/phase3-anomaly.md) — Fase 3: detecção de anomalia e por que o tipo de falha só pode ser agrupado, não classificado
- [docs/phase4-serving.md](docs/phase4-serving.md) — Fase 4: camada de inferência, matriz de risco e a fila de manutenção priorizada
- [docs/phase5-copilot.md](docs/phase5-copilot.md) — Fase 5: por que não tem RAG, como todo número é verificado, e a avaliação com resposta esperada
- [docs/eval-copiloto.json](docs/eval-copiloto.json) — resultado da avaliação, com o texto de cada resposta (auditável)
- [docs/ml-results/](docs/ml-results/) — métricas do modelo, geradas pelo treino (não editadas à mão)
- [docs/adr/](docs/adr/) — decisões de arquitetura: monorepo, SQLAlchemy Core, pin do dbt, pooler do Supabase, histórico sintético, capping de RUL, schema de escrita do ML e a restrição de servibilidade
- [powerbi/](powerbi/) — projeto Power BI em formato PBIP (modelo semântico em TMDL, medidas DAX versionadas). O painel Streamlit é a camada de visualização principal
