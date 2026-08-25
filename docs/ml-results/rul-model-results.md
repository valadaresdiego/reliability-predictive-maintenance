# Resultados — modelo de RUL (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/report.py. Nao editar a mao: rode
     `make train-rul` para atualizar. A narrativa (metodologia, protocolo de
     avaliacao e limitacoes) fica em docs/phase3-ml.md. -->

| Modelo | Familia | CV RMSE | Test RMSE (verdadeiro) | Test RMSE (capado) | Test MAE | Score C-MAPSS (CV, por unidade) | Score C-MAPSS (teste) |
|---|---|---:|---:|---:|---:|---:|---:|
| lstm | sequence | 14,71 | 27,01 | 14,57 | 19,19 | 7,82 | 5.554,21 |
| catboost | tabular | 15,68 | 28,43 | 17,30 | 20,89 | 10,02 | 5.797,94 |
| gbt | tabular | 15,81 | 28,91 | 17,81 | 21,63 | 10,03 | 6.033,02 |
| ridge | tabular | 19,42 | 32,49 | 21,42 | 25,84 | 10,98 | 9.148,52 |
| baseline_mean | tabular | 40,66 | 54,90 | 45,57 | 46,75 | 471,86 | 189.682,82 |

**Promovido no MLflow Model Registry como `cmapss_rul_regressor`:** `catboost`
(score do C-MAPSS ordena, custo de inferencia desempata -- ver "Modelo promovido" abaixo).

## Comparacao e recomendacao

- **Menor RMSE:** `lstm` (27,01)
- **Menor score C-MAPSS:** `lstm` (5.554,21)

Os dois criterios concordam em `lstm`: ele tem tanto o menor erro medio
quanto o menor custo assimetrico.

### Modelo promovido

**`catboost`**, registrado no MLflow Model Registry como `cmapss_rul_regressor`.

**O melhor resultado da execucao nao foi este.** Foi o `lstm` (sequence), com 7,8 contra 10,0 por unidade na validacao cruzada -- uma diferenca de 28,1%, que e material e nao cabe em tolerancia nenhuma.

Ele nao foi promovido por uma **restricao de engenharia, nao de qualidade**: a inferencia (`engineering/ml/score.py`) pontua a frota a partir de uma linha por ativo, e um modelo da familia `sequence` precisa de uma janela de ciclos por unidade. Servi-lo exigiria manter historico recente por ativo no momento da predicao.

As familias servidas hoje sao `tabular`. A restricao esta declarada em [promotion.py](../../engineering/ml/promotion.py) e o relatorio a reporta em vez de escondê-la atras de uma tolerancia alargada -- que produziria a mesma escolha afirmando algo falso, que os modelos seriam equivalentes.

Implementada a inferencia sequencial, basta acrescentar a familia a lista e a decisao muda sozinha.

Contra o `baseline_mean`, o `catboost` reduz o RMSE de 54,90 para 28,43 (48% menor) e o score de 189.683 para 5.798 (33x menor).

### Sequencial vs tabular

O melhor sequencial (`lstm`, RMSE 27,01) contra o melhor
tabular (`catboost`, RMSE 28,43): a arquitetura recorrente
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
| Gerado em | 2026-08-25 17:18 UTC |
| Commit | `d2a5792 (com alteracoes nao commitadas)` |
| Linhas de treino | 61.249 |
| Unidades de treino | 249 |
| Unidades de teste | 248 |
| Features (tabular) | 49 |
| Features (sequencial) | 16 sensores x 30 ciclos |
| Alvo de treino | `rul_capped` (teto 125) |
| Alvo de avaliacao | `rul_raw` (verdadeiro, sem teto) |
| Validacao | GroupKFold(5) por `unit_number` |
