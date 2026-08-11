# Resultados — modelo de RUL (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/report.py. Nao editar a mao: rode
     `make train-rul` para atualizar. A narrativa (metodologia, protocolo de
     avaliacao e limitacoes) fica em docs/phase3-ml.md. -->

| Modelo | CV RMSE | Test RMSE (verdadeiro) | Test RMSE (capado) | Test MAE | Score C-MAPSS |
|---|---:|---:|---:|---:|---:|
| gbt | 15,88 | 28,34 | 17,33 | 20,84 | 5.613,53 |
| ridge | 19,42 | 32,49 | 21,42 | 25,84 | 9.148,52 |
| baseline_mean | 40,66 | 54,90 | 45,57 | 46,75 | 189.682,82 |

**Melhor modelo:** `gbt`, promovido no MLflow Model Registry como
`cmapss_rul_regressor`.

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
ele nao da para dizer se um RMSE de 28 e bom.

## Contexto da execucao

| | |
|---|---|
| Gerado em | 2026-08-11 23:52 UTC |
| Commit | `84c5ff1` |
| Linhas de treino | 61.249 |
| Unidades de treino | 249 |
| Unidades de teste | 248 |
| Features | 49 |
| Alvo de treino | `rul_capped` (teto 125) |
| Alvo de avaliacao | `rul_raw` (verdadeiro, sem teto) |
| Validacao | GroupKFold(5) por `unit_number` |
