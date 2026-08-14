# Fase 4 — Disponibilização (fila de manutenção priorizada)

As Fases 2 e 3 produziram peças que, sozinhas, não respondem a pergunta que abre
o [README](../README.md): *quais ações de manutenção devem ser priorizadas para
reduzir paradas não programadas?*

O motivo é que priorizar exige **duas** informações, e cada fase entregou uma:

| | O que responde | De onde vem |
|---|---|---|
| **Risco** | Quanto falta? Algo mudou? Que tipo de degradação? | Fase 3 — RUL, detector de anomalia, agrupamento |
| **Consequência** | Quanto custa parar? Quão crítico é o ativo? | Fase 2 — criticidade, MTBF, custo, produção perdida |

Um ativo prestes a falhar e de baixa criticidade não disputa a mesma vaga na
oficina que um ativo com folga e criticidade alta. `mart_asset_health` é onde as
duas metades se encontram.

## O buraco que existia

Até aqui o projeto **treinava e avaliava**, mas nada produzia uma previsão
persistida. Isso não é um detalhe: um dashboard não lê um artefato de modelo,
lê uma tabela. Sem a camada de inferência, o modelo registrado no MLflow era um
resultado de pesquisa, não um produto.

A Fase 4 fecha esse buraco com três peças:

```
mart_ml_features_cmapss  ->  score.py  ->  ml.asset_scores  ->  mart_asset_health
     (dbt, Fase 3)          (inferência)      (predições)        (dbt, Fase 4)
```

O resultado do ML volta ao warehouse em **schema próprio** (`ml`), e não em
`raw`: previsão de modelo é dado derivado, cuja validade depende da versão do
modelo que a gerou — misturá-la com a landing zone apagaria a distinção
justamente onde ela importa. Ver [ADR 0007](adr/0007-ml-writeback-schema.md),
que também trata da circularidade aparente do grafo.

## Quem é pontuado

Apenas os ativos do split `test` do C-MAPSS — **248 dos 497**.

Não é recorte arbitrário. As séries de teste são truncadas em um ponto
arbitrário: representam motores **ainda em operação**, cujo RUL verdadeiro não é
observável. As unidades de `train` rodaram até a falha — são histórico, não
frota. Incluí-las encheria o painel de turbinas que já não existem.

O `inner join` no mart torna esse recorte explícito, em vez de deixar metade da
frota com colunas nulas sem explicação. E
`assert_asset_health_covers_the_operating_fleet` garante que o conjunto é
exatamente esse: nem um ativo em operação a menos (uma turbina invisível para a
manutenção é pior que um erro, porque ninguém procura o que não sabe que falta),
nem um ativo histórico a mais.

## O modelo que serve: `gbt`, não o de melhor número

O modelo promovido não é o de melhor métrica. A [política de
promoção](../engineering/ml/promotion.py) tem dois passos:

1. O score assimétrico do C-MAPSS ordena os modelos.
2. Entre os que ficam **dentro de 5% do melhor score**, promove-se o de **menor
   custo de operação em inferência**.

Nos números atuais, o `lstm` tem o melhor score (5.554) e o `gbt` fica 1,1%
atrás (5.614) — dentro da tolerância. O que separa os dois não é tempo de
treino, é o **formato da entrada**: o `gbt` recebe uma linha por ativo (basta o
último ciclo lido), enquanto o LSTM exige uma janela de 30 ciclos por unidade, o
que obriga a manter histórico recente disponível na hora da predição e faz
reprocessar um ativo isolado deixar de ser trivial.

Ganho de 1% não paga essa complexidade. E como é uma **regra**, não um
hardcode: se o modelo sequencial passar a ganhar por margem acima da tolerância,
ele volta a ser promovido automaticamente.

## Como o risco vira prioridade

### Faixa de risco, com escalada por anomalia

A faixa vem do RUL previsto, e é **escalada um nível quando há alarme de
anomalia ativo**:

| RUL previsto | Sem alarme | Com alarme |
|---|---|---|
| < 30 | crítico | crítico |
| 30–60 | alto | **crítico** |
| 60–125 | médio | **alto** |
| ≥ 125 | baixo | **médio** |

A escalada é o ponto principal, e a razão de os dois modelos coexistirem. Eles
respondem perguntas diferentes; quando o detector dispara e o RUL ainda está
alto, os dois **discordam** — e é exatamente esse ativo que merece inspeção,
porque uma das duas leituras está errada e não se sabe qual. Ignorar o alarme
por confiar no número seria descartar a informação mais barata disponível.

O limiar de 125 não é arbitrário: é o teto do alvo de treino
([ADR 0006](adr/0006-rul-capping.md)), acima do qual o modelo não distingue
nada. Virar "baixo" ali é reconhecer o limite do próprio modelo, não afirmar
saúde.

### Matriz de risco, não score composto

A prioridade sai do cruzamento entre faixa de risco e criticidade do ativo:

| risco \ criticidade | high | medium | low |
|---|---|---|---|
| **crítico** | P1 | P1 | P2 |
| **alto** | P1 | P2 | P3 |
| **médio** | P2 | P3 | P4 |
| **baixo** | P3 | P4 | P4 |

Escolhida deliberadamente no lugar de um índice composto com pesos. Um score que
multiplica RUL por criticidade por custo produz um número que ninguém consegue
contestar nem explicar em reunião — os pesos seriam invenção. A matriz é
discutível **célula a célula** com o time de manutenção, que é exatamente o que
se quer de uma regra de priorização.

A regra vive em [macro dbt](../dbt/reliability_dbt/macros/asset_risk.sql), pelo
mesmo motivo das fórmulas de KPI: é regra de negócio versionada e revisável, não
detalhe enterrado dentro de um `select`.

`assert_priority_respects_the_risk_matrix` verifica que a matriz é **monotônica**
— um ativo mais crítico nunca recebe prioridade mais branda que um menos crítico
no mesmo risco. Isso não é redundante com o teste de domínio: um erro de
digitação numa célula passaria pelo `accepted_values` sem reclamar e produziria
uma fila que despriorriza justamente os ativos mais caros de perder.

### A fila

`priority_rank` é materializado como coluna, ordenando por prioridade, depois por
menor RUL, depois por maior custo histórico. Materializado — e não deixado para
cada consumidor ordenar — para que o Power BI e a API leiam a **mesma** fila. Se
cada um ordenasse por conta própria, duas telas mostrariam ordens diferentes para
o mesmo dia.

## Proveniência

Cada linha carrega `rul_model_name`, `rul_model_version` e `scored_at`. Sem isso,
uma previsão errada no painel seria impossível de rastrear até o modelo que a
produziu — e "o modelo errou" vira uma afirmação não verificável.

## Como rodar

```bash
make score-fleet                          # pontua e grava em ml.asset_scores
python -m engineering.ml.score --no-write # sem gravar, para inspecionar

cd dbt/reliability_dbt && dbt build --select +mart_asset_health
```

Ou pelo Airflow: DAG `score_fleet`, que pontua, verifica a cobertura da frota e
reconstrói apenas o ramo do mart.

A ordem completa é `run_dbt` → `train_rul_model` → `score_fleet`. Os três são
DAGs separados por **cadência**, não por dependência técnica: treinar é caro e só
faz sentido quando a camada de features muda; pontuar é barato e faz sentido a
cada leitura nova. Juntá-los obrigaria a retreinar para atualizar o painel.

## Limitações

- **Não há histórico de previsões.** `ml.asset_scores` é reconstruída inteira a
  cada execução, então o mart mostra sempre o estado atual. Medir a acurácia da
  previsão contra o que de fato aconteceu exigiria uma tabela append-only com
  snapshot por data — e é o próximo passo natural quando houver falhas reais para
  comparar.
- **A atribuição de modo de falha é pouco confiável para unidades pouco
  degradadas.** Uma unidade truncada cedo pode não ter degradado ainda, e nesse
  caso a direção do desvio é ruído. Por isso `fault_mode_deviation` (a norma do
  desvio antes de normalizar) viaja junto: valor baixo significa que o cluster
  atribuído não merece confiança. O mart expõe o número, mas **não** define um
  limiar de corte — isso depende de calibração com a operação.
- **A matriz de risco não foi validada com nenhum time de manutenção.** As
  células são uma proposta defensável, não uma regra acordada. É a primeira coisa
  a revisar em um cenário real.
- **Host e container têm registries de MLflow separados.** Não é bug, é o
  desenho atual: o `docker-compose.yaml` define
  `MLFLOW_TRACKING_URI=sqlite:////opt/airflow/mlflow/mlflow.db`, persistido no
  host em `./mlflow/`, enquanto `train.DEFAULT_TRACKING_URI` aponta para
  `mlflow.db` na raiz do repositório. Cada ambiente registra no seu.

  A consequência prática: `score_fleet` só encontra um modelo dentro do
  container se `train_rul_model` tiver rodado **lá**. Treinar no host e pontuar
  no container não funciona — e não funcionaria nem montando o arquivo, porque
  os artefatos ficam gravados com caminho absoluto da máquina que treinou
  (`file:C:/projetos/.../mlruns/...`).

  Isso **não** impede o DAG de funcionar: rodando `train_rul_model` dentro do
  container, o `score_fleet` completo passa lá (verificado com `airflow dags
  test` — as três tasks verdes e 21/21 no `dbt build`). O que não funciona é
  cruzar os dois ambientes.

  Para um cenário real com várias máquinas, a resposta é um **servidor de
  tracking do MLflow** com artifact store compartilhado — que é exatamente o que
  "modelos versionados" da Fase 4 pede, e o próximo passo desta fase. O
  `score.py` já honra `MLFLOW_TRACKING_URI`, então é configuração, não código.
  Enquanto isso, o erro diz qual store foi consultado e por que está vazio, em
  vez de estourar um traceback de dentro do MLflow.

  Detalhe que dá confiança no determinismo: treinado no host e no container de
  forma independente, o pipeline promoveu o **mesmo modelo** (`gbt`) e pontuou a
  frota com os **mesmos números** (248 ativos, 60 alarmes, 3 sem cluster).

- **Ainda não há API nem dashboard.** O mart é a fundação dos dois; nenhum dos
  dois existe.
