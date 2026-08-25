# Architecture Decision Records

Decisões de arquitetura com consequência duradoura, registradas no formato
Contexto / Decisão / Consequências. Cada uma existia antes só como comentário
inline no código — o objetivo aqui é que a razão sobreviva ao arquivo em que
foi escrita.

| # | Decisão | Status |
|---|---|---|
| [0001](0001-monorepo.md) | Monorepo em vez de repositório separado para o dbt | Aceita |
| [0002](0002-sqlalchemy-core.md) | SQLAlchemy Core em vez de `pandas.to_sql`/`read_sql` | Aceita |
| [0003](0003-dbt-version-pin.md) | Pin exato de `dbt-core`/`dbt-postgres` | Aceita |
| [0004](0004-supabase-session-pooler.md) | Pooler do Supabase em modo session | Aceita |
| [0005](0005-synthetic-failure-history.md) | Histórico multi-falha sintético separado da telemetria | Aceita |
| [0006](0006-rul-capping.md) | Teto do RUL em 125 ciclos | Aceita |
| [0007](0007-ml-writeback-schema.md) | Predições de ML voltam ao warehouse em schema próprio (`ml`) | Aceita |
| [0008](0008-restricao-de-servibilidade.md) | Só famílias tabulares são promovidas para servir | Aceita |
