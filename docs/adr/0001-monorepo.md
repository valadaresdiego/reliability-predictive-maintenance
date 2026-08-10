# 0001 — Monorepo em vez de repositório separado para o dbt

**Status:** Aceita

## Contexto

A plataforma tem três blocos de código que poderiam viver em repositórios
distintos: `engineering/` (ingestão e geração de dados), `dbt/` (transformação)
e `airflow/` (orquestração). A prática comum em empresas maiores é separar as
transformações do dbt em um repositório próprio, e a pergunta apareceu
naturalmente ao revisar o projeto.

Três argumentos foram avaliados:

1. **"A ingestão roda antes do dbt, então deveriam ser separados."** Isso é uma
   dependência de *runtime*, resolvida pelo orquestrador (Airflow, `source
   freshness`). Não diz nada sobre layout de repositório — repositórios
   separados executam na ordem certa sem dificuldade.

2. **"Separar permitiria reusar o dbt."** Reuso em dbt não se resolve cortando o
   repositório:
   - reuso de macros/testes → **dbt package** (`packages.yml`);
   - reuso de modelos por outro time → **dbt Mesh** (`access`, `groups`,
     cross-project `ref`);
   - mesmas transformações em outro ambiente → **targets** e `vars`.

3. **O acoplamento real é o contrato do schema `raw.*`.** Quando a ingestão
   adiciona uma coluna, o `staging` do dbt muda junto. A Fase 2 provou isso na
   prática: criar `asset_lifecycle_runs` tocou `engineering/synthetic/
   generators/lifecycle.py` **e** `stg_asset_lifecycle_runs.sql` no mesmo
   commit. Em dois repositórios isso vira dois PRs com uma janela em que um dos
   lados está quebrado — o padrão *distributed monolith*.

Empresas que separam de fato o fazem por **ownership e permissão** (Analytics
Engineers embarcados em domínios não devem ter write access no Airflow/infra de
produção) e porque o CI é genuinamente diferente. E quando separam, normalmente
separam **por domínio** (`dbt-finance`, `dbt-supply-chain`), não "plataforma vs
dbt". Nenhuma dessas condições existe em um projeto de um único autor.

## Decisão

Manter um único repositório, e obter cadência independente por área com **path
filters no CI** (`.github/workflows/python.yml` e `dbt.yml`) em vez de separação
física.

Para não fechar a porta, a dívida que impediria uma extração futura foi paga:

- `seed-paths` era `["../../reference_data"]` — a configuração de build do dbt
  escapava da raiz do próprio projeto. Os CSVs foram movidos para
  `dbt/reliability_dbt/seeds/`, território canônico de seed, e `seed-paths`
  passou a ser `["seeds"]`.
- Os marts de confiabilidade têm `contract: enforced`, o que torna a fronteira
  de consumo explícita e verificável — muito mais do que o layout de pastas.

## Consequências

- Mudanças que atravessam Python e dbt continuam sendo um commit atômico.
- O CI precisa de path filters para não rodar tudo a cada push; sem eles, o
  monorepo custaria tempo de build desnecessário.
- `engineering/common/config.py` lê os CSVs de referência de dentro do projeto
  dbt. É uma dependência de leitura sobre um arquivo versionado — fraca, e na
  direção certa (os dados de referência são dimensionais, pertencem à camada
  analítica).
- **Caminho de migração**, se um dia a separação fizer sentido: o projeto dbt já
  é autocontido e pode ser movido como está; o lado Python passaria a ler as
  dimensões do schema `seeds` no warehouse em vez dos CSVs, e o Airflow trocaria
  o bind mount `../dbt` por um clone/submodule no build da imagem.
