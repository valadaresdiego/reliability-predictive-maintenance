# Resultados — modelo de RUL (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/report.py. Nao editar a mao: rode
     `make train-rul` para atualizar. A narrativa (metodologia, protocolo de
     avaliacao e limitacoes) fica em docs/phase3-ml.md. -->

| Modelo | Familia | CV RMSE | Test RMSE (verdadeiro) | Test RMSE (capado) | Test MAE | Score C-MAPSS |
|---|---|---:|---:|---:|---:|---:|
| lstm | sequence | 14,71 | 27,01 | 14,57 | 19,19 | 5.554,21 |
| catboost | tabular | 15,86 | 28,20 | 17,11 | 20,51 | 6.088,29 |
| gbt | tabular | 15,88 | 28,34 | 17,33 | 20,84 | 5.613,53 |
| ridge | tabular | 19,42 | 32,49 | 21,42 | 25,84 | 9.148,52 |
| baseline_mean | tabular | 40,66 | 54,90 | 45,57 | 46,75 | 189.682,82 |

**Promovido no MLflow Model Registry como `cmapss_rul_regressor`:** `gbt`
(score do C-MAPSS ordena, custo de inferencia desempata -- ver "Modelo promovido" abaixo).

## Comparacao e recomendacao

- **Menor RMSE:** `lstm` (27,01)
- **Menor score C-MAPSS:** `lstm` (5.554,21)

Os dois criterios concordam em `lstm`: ele tem tanto o menor erro medio
quanto o menor custo assimetrico.

### Modelo promovido

**`gbt`**, registrado no MLflow Model Registry como `cmapss_rul_regressor`.

Note que o melhor score e do `lstm` (5.554 contra 5.614), e mesmo assim nao e ele o promovido. A diferenca e de 1,1%, dentro da tolerancia de 5% -- os dois sao equivalentes na pratica, e entre equivalentes
ganha o mais barato de operar.

O que separa os dois nao e tempo de treino, e o **formato da entrada**. O `gbt` (tabular) recebe uma linha por ativo: basta o ultimo ciclo lido. O `lstm` (sequence) precisa de uma janela de ciclos por unidade, o que obriga a
manter historico recente disponivel no momento da predicao e faz reprocessar um ativo isolado
deixar de ser trivial.

Isso e uma regra, nao uma escolha manual: se o modelo sequencial passar a ganhar por margem
acima da tolerancia, ele volta a ser promovido automaticamente. Ver [promotion.py](../../engineering/ml/promotion.py).

Contra o `baseline_mean`, o `lstm` reduz o RMSE de 54,90 para 27,01 (51% menor) e o score de 189.683 para 5.554 (34x menor).

### Sequencial vs tabular

O melhor sequencial (`lstm`, RMSE 27,01) contra o melhor
tabular (`catboost`, RMSE 28,20): a arquitetura recorrente
compensa o custo neste dataset.

O lado operacional pesa na decisao tanto quanto a metrica. Os modelos tabulares
treinam em segundos e recebem uma linha por vez -- basta o ultimo ciclo do ativo.
O LSTM leva minutos por fold em CPU e exige uma janela de 30 ciclos por unidade na
inferencia, o que obriga a manter historico recente disponivel no momento da predicao
e complica reprocessar um ativo isolado. E esse custo, e nao a metrica sozinha, que a
politica de promocao arbitra abaixo.

## Como ler estes numeros

- **Test RMSE (verdadeiro)** e a metrica principal: calculada contra o RUL real
  do `RUL_FD004.txt`, sem teto. E a comparavel com a literatura (~22-30 para o
  FD004, o subset mais dificil dos quatro).
- **Test RMSE (capado)** e diagnostico do objetivo de treino, nao resultado.
  Fica sistematicamente melhor porque 27% das unidades de teste tem RUL
  real acima do teto de 125 -- comparar a previsao com o teto zera o erro
  dessas unidades por construcao.
- **Score C-MAPSS** penaliza previsao atrasada mais que antecipada (prever tarde
  significa a turbina falhar antes de a manutencao chegar). E uma soma, entao
  cresce com o numero de unidades avaliadas.
- **CV RMSE** vem de `GroupKFold` por unidade sobre o treino, contra o alvo
  capado -- por isso nao e diretamente comparavel com as colunas de teste.

O `baseline_mean` preve sempre a media do treino. Existe para dar escala: sem
ele nao da para dizer se um RMSE de 27 e bom.

## Contexto da execucao

| | |
|---|---|
| Gerado em | 2026-08-14 18:09 UTC |
| Commit | `09f091b (com alteracoes nao commitadas)` |
| Linhas de treino | 61.249 |
| Unidades de treino | 249 |
| Unidades de teste | 248 |
| Features (tabular) | 49 |
| Features (sequencial) | 16 sensores x 30 ciclos |
| Alvo de treino | `rul_capped` (teto 125) |
| Alvo de avaliacao | `rul_raw` (verdadeiro, sem teto) |
| Validacao | GroupKFold(5) por `unit_number` |
