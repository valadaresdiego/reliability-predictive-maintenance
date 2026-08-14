# 0007 — Predições de ML voltam ao warehouse em schema próprio (`ml`)

**Status:** Aceita

## Contexto

A Fase 4 precisa de uma tabela que responda "qual o estado de saúde do ativo
EQ-0042 agora". Até a Fase 3, nada disso existia: o pipeline treinava e
avaliava, mas nenhuma previsão era persistida em lugar nenhum. Um dashboard não
lê um artefato de modelo — lê uma tabela.

Isso cria um desenho incomum. As features de ML são construídas **pelo dbt**
(`mart_ml_features_cmapss`), o modelo é treinado em Python sobre elas, e agora o
resultado precisa voltar para o dbt para ser cruzado com os KPIs de
confiabilidade da Fase 2. O grafo aparenta ser circular:

```
dbt (features) → treino → scoring → dbt (mart_asset_health)
```

Três opções foram consideradas:

1. **Gravar em `raw`**, junto com os dados ingeridos.
2. **Calcular tudo em Python** e publicar o mart final pelo próprio Python.
3. **Schema próprio `ml`**, declarado ao dbt como *source*.

## Decisão

Opção 3. `engineering/ml/score.py` grava em `ml.asset_scores`, e o dbt declara
esse schema como source em `_staging__sources.yml`.

**Por que não `raw`:** seria mentir sobre a procedência. `raw` é a landing zone
de sistemas de origem — dado bruto ingerido, cuja autoridade é externa. Uma
previsão de modelo é o oposto: é derivada, é produto do próprio warehouse, e sua
validade depende da versão do modelo que a gerou. Misturar as duas coisas no
mesmo schema apagaria a distinção justamente onde ela mais importa, que é na
hora de auditar de onde veio um número.

**Por que não publicar o mart pelo Python:** perderia as três coisas que fazem a
camada dbt valer a pena — testes declarativos sobre o resultado, linhagem
visível no grafo, e a regra de priorização versionada como macro revisável em
vez de enterrada em pandas. O cruzamento entre risco (Fase 3) e consequência
(Fase 2) é *modelagem analítica*, e é território do dbt.

**Sobre a circularidade:** ela é aparente, não real. No grafo do dbt,
`ml.asset_scores` é uma **source**, não um modelo — o dbt nunca a constrói, só a
lê. O ciclo existe no *pipeline*, e é resolvido pelo orquestrador: o Airflow
encadeia `run_dbt` → `train_rul_model` → `score_fleet` → `run_dbt` novamente.
Isso é a mesma natureza da dependência que já existia entre ingestão e dbt desde
a Fase 1 (ver [ADR 0001](0001-monorepo.md)): ordem de execução é
responsabilidade de runtime, não de layout.

## Consequências

- `dbt build` completo depende de `ml.asset_scores` existir. Em um ambiente novo,
  a primeira execução precisa da ordem correta, e `mart_asset_health` falha até
  o primeiro scoring rodar. É um custo real, aceito em troca da separação de
  procedência.
- A tabela é reconstruída inteira a cada scoring (`write_table` faz drop+create).
  Não há histórico de previsões: `mart_asset_health` mostra sempre o estado
  atual. Guardar histórico — para medir a acurácia da previsão contra o que de
  fato aconteceu — exigiria uma tabela append-only com snapshot por data, e é o
  próximo passo natural quando houver falhas reais para comparar.
- `rul_model_name` e `rul_model_version` viajam junto com cada linha. Sem isso
  uma previsão errada no painel seria impossível de rastrear até o modelo que a
  produziu.
- O schema `ml` fica disponível para os próximos artefatos de inferência
  (probabilidade de falha em N ciclos, agrupamentos futuros) sem nova decisão.
