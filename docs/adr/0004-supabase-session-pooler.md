# 0004 — Pooler do Supabase em modo session (porta 5432)

**Status:** Aceita

## Contexto

O Supabase expõe três formas de conexão:

| Forma | Host | Porta |
|---|---|---|
| Conexão direta | `db.<project-ref>.supabase.co` | 5432 |
| Pooler — modo session | `aws-0-<região>.pooler.supabase.com` | 5432 |
| Pooler — modo transaction | `aws-0-<região>.pooler.supabase.com` | 6543 |

O pooler em **modo transaction** devolve a conexão ao pool a cada transação, o
que descarta estado de sessão — `search_path`, temp tables, prepared
statements. O dbt depende desse estado, e `engineering/common/db.py` executa
`DROP` + `CREATE` + `INSERT` como uma sequência multi-statement na mesma
transação.

Há também uma pegadinha de credencial: no **pooler**, o usuário vem no formato
`postgres.<project-ref>` (o project-ref vai no *usuário*, não no nome do banco,
que continua sendo `postgres`). Trocar os dois produz uma falha de autenticação
cuja mensagem não indica a causa — foi exatamente o que aconteceu na primeira
configuração do `.env`.

## Decisão

Usar o pooler em **modo session** (porta 5432) ou a conexão direta. Nunca a
porta 6543. Documentado em `.env.example`, `airflow/.env.example`,
`dbt/README.md` e `airflow/README.md`.

## Consequências

- Menos conexões simultâneas disponíveis do que no modo transaction. Irrelevante
  na escala deste projeto (`threads: 4` no dbt).
- O projeto no plano gratuito do Supabase **pausa automaticamente** após dias
  sem atividade, e a falha aparece como timeout de conexão — não como erro de
  credencial. Já ocorreu neste projeto; retomar pelo painel resolve. É uma das
  razões para os DAGs terem `retries` (ADR relacionado: ver `airflow/dags/`).
