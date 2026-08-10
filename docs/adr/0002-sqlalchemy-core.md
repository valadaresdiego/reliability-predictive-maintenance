# 0002 — SQLAlchemy Core em vez de `pandas.to_sql`/`read_sql`

**Status:** Aceita

## Contexto

`engineering/common/db.py` roda em dois ambientes com versões diferentes de
SQLAlchemy:

- **Local:** SQLAlchemy 2.x, instalada pelo `pyproject.toml`.
- **Airflow (`apache/airflow:2.9.3`):** SQLAlchemy 1.4.x, trazida pela própria
  imagem. Forçar `SQLAlchemy>=2.0` no container quebra o webserver e o
  scheduler com `MappedAnnotationError` em `TaskInstance` — o ORM interno do
  Airflow 2.9.x depende da 1.4.

A implementação original usava `pandas.to_sql()` / `pandas.read_sql()`. Dentro
do container isso falhava com `AttributeError: 'Connection' object has no
attribute 'cursor'`: o pandas consulta `pandas.compat._optional.VERSIONS`, que
exige `sqlalchemy >= 2.0.0` para reconhecer um `Engine`/`Connection` do
SQLAlchemy; abaixo disso ele silenciosamente cai em um caminho legado que
espera um objeto DBAPI cru.

Não existe combinação de versões que satisfaça ao mesmo tempo a exigência do
pandas (`>=2.0`) e a do Airflow (`1.4.x`).

## Decisão

Não usar as camadas de IO do pandas. `write_table()` e `read_table()` são
escritos em **SQLAlchemy Core** (`Table`, `insert()`, `select()`, `text()`), API
estável entre 1.4 e 2.0. O `pyproject.toml` declara `SQLAlchemy>=1.4` para
refletir o ambiente real, em vez de `>=2.0`.

## Consequências

- O mesmo código roda nos dois ambientes sem branch de versão.
- Perde-se a conveniência do `to_sql`: a criação de tabela é explícita
  (`_sqlalchemy_type_for_series` mapeia dtype do pandas para tipo SQL). Em
  compensação o controle é maior — o `DROP TABLE ... CASCADE` + `CREATE` +
  `INSERT` acontece em uma única transação, o que a implementação com pandas
  não garantia.
- Um bug relacionado desapareceu no caminho: a checagem `inspect(engine)
  .has_table()` abria uma conexão própria, fora da transação, e deixava um
  backend `idle in transaction` segurando lock — o que travou uma execução do
  DAG por ~20 minutos até ser diagnosticado via `pg_stat_activity`.
