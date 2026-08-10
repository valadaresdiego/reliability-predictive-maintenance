# 0003 — Pin exato de `dbt-core` e `dbt-postgres`

**Status:** Aceita

## Contexto

`dbt-postgres~=1.8.0` (e igualmente `>=1.8`) resolvia, no pip, para **dbt
Fusion** — `dbt-core 2.0.0-alpha`, o novo motor do dbt. O build falhava com:

```
InvalidConfig: The 'postgres' adapter is not yet supported by dbt Fusion
```

O erro é confuso porque o pacote instalado *chama-se* `dbt-postgres`; o que
mudou foi o `dbt-core` que ele arrasta junto.

O problema foi corrigido em `airflow/requirements.txt`, mas o `pyproject.toml`
ficou com `dbt-postgres>=1.8` por mais tempo — ou seja, um
`pip install -e ".[dev]"` limpo (passo documentado no README) reproduzia a
quebra no ambiente local, mesmo com o container já funcionando.

## Decisão

Pinar a versão **exata** nos dois lugares, mantendo-os iguais:

```
dbt-core==1.12.0
dbt-postgres==1.11.0
```

## Consequências

- Dev local e container Airflow rodam exatamente a mesma versão do dbt — o CI
  também (`.github/workflows/dbt.yml` instala via `pyproject.toml`).
- Atualizar o dbt passa a ser uma mudança deliberada em dois arquivos, não um
  efeito colateral de reinstalar dependências.
- Quando o adapter Postgres do Fusion amadurecer, a migração deve ser avaliada
  explicitamente — o pin garante que ela não aconteça por acidente.
