# Fase 3 — Ciência de Dados (predição de RUL)

Prever a **vida útil restante** (RUL, *Remaining Useful Life*) de cada turbina a
partir das séries de sensores do NASA C-MAPSS FD004.

As outras duas perguntas sobre o mesmo motor — *algo mudou agora?* e *que tipo
de falha?* — estão em [phase3-anomaly.md](phase3-anomaly.md), sobre a mesma
camada de features.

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

## Modelos: duas famílias

| Modelo | Família | O que traz |
|---|---|---|
| `baseline_mean` | tabular | Prevê sempre a média do treino. Piso de comparação. |
| `ridge` | tabular | Quanto do sinal é capturado sem interação entre features. |
| `gbt` (HistGradientBoosting) | tabular | Não-linearidade e interação, onde está o sinal de degradação. |
| `catboost` | tabular | Mesmo território do `gbt`, com crescimento simétrico de árvore. Contraponto direto: se dois boosters independentes chegam perto, o número vem do sinal nos dados e não de uma escolha feliz de hiperparâmetro. |
| `lstm` | sequencial | Único que vê a **série**, em vez de um resumo dela. |

A diferença entre as famílias não é só de algoritmo, é de **formato de dado**:

- **Tabular** — cada ciclo é uma linha independente, e a tendência chega
  mastigada nas features móveis calculadas no dbt. 49 features.
- **Sequencial** — recebe janelas de 30 ciclos × 16 sensores e aprende a
  estrutura temporal sozinho. Por isso recebe só os z-scores: alimentá-lo com
  as médias móveis seria redundante, já que ele as reconstrói da janela.

As duas compartilham o **mesmo protocolo de avaliação** (último ciclo de cada
unidade de teste, contra o RUL verdadeiro) e a **mesma validação** (`GroupKFold`
por unidade). É isso que mantém os números comparáveis na mesma tabela.

Uma armadilha específica do caso sequencial: janelas vizinhas do mesmo motor se
sobrepõem em até 29 dos 30 passos. Agrupar por unidade no split é ainda mais
crítico aqui do que no tabular — sem isso, quase a mesma sequência apareceria dos
dois lados e o early stopping pararia no ponto de sobreajuste.

O padding também importa. Unidades mais curtas que a janela são preenchidas
repetindo a primeira leitura, **não com zero**: zero é um z-score válido (a média
do regime), então o modelo leria o preenchimento como "sensor em condição
nominal" em vez de "sem dado".

## Resultados e recomendação

**→ [ml-results/rul-model-results.md](ml-results/rul-model-results.md)**

A tabela, a comparação entre modelos e a recomendação são **geradas pelo próprio
treino** ([report.py](../engineering/ml/report.py)), não transcritas à mão. O
MLflow é gitignored — banco e binários não pertencem ao repositório —, então sem
esse artefato os resultados existiriam só na máquina de quem treinou. O relatório
carrega o commit e as dimensões do dataset junto, para que os números sejam
auditáveis.

**O modelo promovido é escolhido pelo score do C-MAPSS, não pelo RMSE.** Os dois
critérios podem apontar modelos diferentes, e nesse caso seguir o RMSE promoveria
o que erra mais caro: em manutenção preditiva, prever tarde significa parada não
programada, enquanto prever cedo apenas antecipa uma intervenção já planejada.
A lógica está em `select_best()`, e o relatório publica os dois rankings quando
divergem.

## Como rodar

```bash
pip install -e ".[ml]"

python -m engineering.ml.train                 # todos os modelos, com MLflow
python -m engineering.ml.train --model lstm    # só um
python -m engineering.ml.train --no-mlflow     # sem rastreamento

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
- Nenhum hiperparâmetro foi otimizado por busca — os valores são escolhas
  razoáveis de partida. Uma busca provavelmente estreitaria a diferença entre
  os modelos, o que reforça a leitura de que a distância entre eles é menor do
  que a distância de todos para o baseline.
- O LSTM foi treinado em CPU. Arquiteturas maiores ou mais épocas ficariam
  inviáveis nesse setup, então o resultado dele é um piso, não um teto.
- Não há Transformer nem modelos de sobrevivência (Weibull, Cox), que seriam os
  próximos candidatos naturais.
- Os ciclos históricos sintéticos não têm telemetria, então nunca poderão
  alimentar um modelo de degradação — é fiel ao cenário real (histórico de
  manutenção no SAP é bem mais antigo que a instrumentação IoT).
