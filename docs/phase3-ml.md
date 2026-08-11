# Fase 3 — Ciência de Dados (predição de RUL)

Prever a **vida útil restante** (RUL, *Remaining Useful Life*) de cada turbina a
partir das séries de sensores do NASA C-MAPSS FD004.

## Princípio de linhagem

O treino consome **exclusivamente** telemetria real (`raw.cmapss_cycles`,
`raw.cmapss_rul`). O histórico multi-falha sintético (`asset_lifecycle_runs`,
`maintenance_logs`, `maintenance_orders`) existe para os KPIs de confiabilidade
da Fase 2 e **nunca** entra em uma feature — ver
[ADR 0005](adr/0005-synthetic-failure-history.md).

Isso não é só convenção: `assert_ml_features_have_no_synthetic_leakage` compara
a contagem de linhas do mart de features com `stg_cmapss__cycles`, então
qualquer join acidental com uma tabela sintética quebra o build. É o vazamento
que mais importa impedir, porque seria silencioso — o modelo apenas ficaria bom
demais.

## Features (em dbt, não em pandas)

`mart_ml_features_cmapss` — uma linha por ciclo de sensor (102.463), 49 features.

A camada de features vive no dbt para que a definição fique versionada, testada
e documentada junto com o resto do warehouse, e para que **treino e inferência
leiam exatamente a mesma tabela** — eliminando a divergência clássica entre as
duas.

Três armadilhas específicas do FD004, tratadas explicitamente:

| Armadilha | Tratamento |
|---|---|
| **6 regimes operacionais.** O mesmo sensor tem escalas completamente diferentes entre regimes. Normalizar no agregado faz o modelo aprender a *identificar o regime* em vez de medir degradação — é o erro clássico neste dataset. | Z-score **por regime**. `assert_ml_features_are_regime_normalized` verifica média ≈ 0 e desvio ≈ 1 *dentro* de cada regime. |
| **Vazamento transdutivo.** Calcular médias/desvios sobre o dataset inteiro faz a normalização carregar informação do conjunto de teste. | Estatísticas calculadas **só sobre unidades de treino**. |
| **Sensores mortos.** Os sensores 01, 05, 16, 18 e 19 têm no máximo 6 valores distintos em todo o FD004 — são constantes dentro de cada regime e só codificam o regime, já capturado explicitamente. | Excluídos. Restam **16 de 21**. |
| **Regime ausente do treino.** Um `inner join` com as estatísticas por regime descartaria essas linhas *em silêncio* — em inferência isso vira "o motor sumiu do batch" em vez de uma previsão. | `left join` com fallback para a estatística global do treino, e a linha é marcada em `is_unseen_regime`. No FD004 completo é sempre `false` (os 6 regimes ocorrem nos dois splits), mas o caso deixou de ser silencioso. |

Além do z-score, cada sensor tem média e desvio móveis de uma janela de 5
ciclos: o sinal de degradação está na **tendência**, não no valor instantâneo.
As janelas são estritamente causais (`rows between 4 preceding and current row`)
— nenhuma feature enxerga o futuro do próprio motor.

## Alvo e protocolo de avaliação

**Treino:** `rul_capped = least(rul_raw, 125)`. A degradação não é observável no
início da vida, então prever "faltam 400 ciclos" é ruído que distorce a perda.
Ver [ADR 0006](adr/0006-rul-capping.md).

**Avaliação:** contra o **RUL verdadeiro sem teto**, e isso importa muito.
27% das unidades de teste têm RUL real acima de 125; avaliar contra o alvo
capado zeraria o erro dessas unidades por construção e produziria um RMSE
enganosamente melhor que o da literatura. Treinar com teto e avaliar contra o
valor verdadeiro é a convenção dominante no C-MAPSS desde Heimes (2008).

**Conjunto de teste:** apenas o **último ciclo de cada unidade** de teste (248
predições). Não é amostragem por conveniência — é o protocolo do dataset: as
séries de teste são truncadas em um ponto arbitrário e `RUL_FD004.txt` dá o RUL
verdadeiro naquele ponto.

**Validação:** `GroupKFold` por `unit_number`. Split aleatório por linha vazaria
— ciclos consecutivos do mesmo motor são quase idênticos, então o mesmo motor
apareceria no treino e na validação.

## Métricas

Duas, sempre reportadas juntas:

- **RMSE** — trata erro antecipado e atrasado como equivalentes.
- **Score assimétrico do C-MAPSS** (Saxena et al., PHM'08) — penaliza previsão
  *atrasada* mais que *antecipada*: `exp(d/10)-1` contra `exp(-d/13)-1`. Prever
  tarde significa a turbina falhar antes da manutenção chegar; prever cedo só
  antecipa uma intervenção. É a métrica que reflete a prioridade real de
  manutenção — e a que torna o resultado comparável com a literatura.

## Resultados

**→ [ml-results/rul-model-results.md](ml-results/rul-model-results.md)**

A tabela de métricas é **gerada pelo próprio treino** ([report.py](../engineering/ml/report.py)),
não transcrita à mão. O MLflow é gitignored — banco e binários não pertencem ao
repositório —, então sem esse artefato os resultados existiriam só na máquina de
quem treinou, e a documentação ficaria livre para divergir do que o código
produz. O relatório carrega o commit e as dimensões do dataset junto, para que
os números sejam auditáveis.

Três modelos são comparados: `gbt` (HistGradientBoosting), `ridge` e
`baseline_mean`. O baseline existe para dar escala — sem ele não dá para dizer
se um RMSE de 28 é bom.

O resultado do `gbt` fica dentro da faixa publicada para o FD004 (~22–30), que é
o subset mais difícil dos quatro — 6 regimes operacionais e 2 modos de falha.

## Como rodar

```bash
pip install -e ".[ml]"

python -m engineering.ml.train                # todos os modelos, com MLflow
python -m engineering.ml.train --model gbt    # só um
python -m engineering.ml.train --no-mlflow    # sem rastreamento

mlflow ui --backend-store-uri sqlite:///mlflow.db
```

Ou pelo Airflow: DAG `train_rul_model` (requer `run_dbt` já executado).

## Rastreamento e registro

MLflow com backend **SQLite**, não file store: o backend de arquivos entrou em
modo de manutenção no MLflow 3.x e, mais importante, não suporta Model Registry
— que é exatamente o que a Fase 4 precisa para versionar modelos.

Cada execução registra parâmetros, métricas e o modelo serializado. O melhor
modelo pelo RMSE de teste é promovido ao registry como `cmapss_rul_regressor`.
O DAG falha se o melhor modelo não superar o baseline — guarda mínima para que
uma regressão na camada de features não passe despercebida.

## Limitações

- O modelo não distingue RUL de 300 e de 200 (ambos viram 125). Serve para
  priorizar manutenção, não para planejamento de longo prazo.
- Não há modelo sequencial (LSTM/Transformer). Trabalhos publicados obtêm ganho
  modesto sobre gradient boosting no FD004 ao custo de bem mais complexidade.
- Os ciclos históricos sintéticos não têm telemetria, então nunca poderão
  alimentar um modelo de degradação — é fiel ao cenário real (histórico de
  manutenção no SAP é bem mais antigo que a instrumentação IoT).
