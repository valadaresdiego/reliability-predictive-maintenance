# Resultados — deteccao de anomalia (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/anomaly_report.py. Nao editar a mao:
     rode `make detect-anomalies` para atualizar. A narrativa (metodologia,
     origem do rotulo e limitacoes) fica em docs/phase3-anomaly.md. -->

| Detector | AUC | Taxa de deteccao | Falso alarme | Antecedencia (mediana) | Antecedencia (media) |
|---|---:|---:|---:|---:|---:|
| `isolation_forest` | 0,996 | 98,0% | 2,0% | 29 ciclos | 33 ciclos |
| `mahalanobis` | 0,989 | 71,1% | 0,8% | 19 ciclos | 22 ciclos |
| `mean_abs_z` | 0,963 | 59,5% | 2,0% | 14 ciclos | 16 ciclos |
| `pca_residual` | 0,873 | 51,3% | 0,4% | 28 ciclos | 31 ciclos |

## Recomendacao

**`isolation_forest`** — avisa com **29 ciclos** de antecedencia (mediana), detecta 98,0% das unidades e dispara em falso em 2,0% delas.

Aqui os dois criterios concordam: `isolation_forest` tem tanto o maior AUC quanto a
maior antecedencia dentro do orcamento de falso alarme, o que simplifica a decisao.

Contra o piso `mean_abs_z` (AUC 0,963, antecedencia 14 ciclos, falso alarme 2,0%), o
ganho do `isolation_forest` e o que justifica manter um modelo ajustado em vez de
uma regra de uma linha sobre os z-scores.

### Como isso vira operacao

O detector nao substitui o modelo de RUL: responde a outra pergunta. O RUL diz *quanto*
falta e permite priorizar a fila de manutencao; o detector diz *que algo mudou agora*,
sem depender de a previsao numerica estar calibrada. Na pratica os dois se cobrem --
o alarme abre a inspecao, o RUL define a posicao dela na fila.

A regra de alarme em vigor: EWMA com alpha 0,15, limiar no quantil
0,99 da distribuicao saudavel e 5 ciclos consecutivos
acima dele. A persistencia e o que separa degradacao de ruido de sensor, ao custo de alguns
ciclos de atraso -- e o mostrador certo para calibrar a tolerancia da operacao a falso alarme.

## Como ler estes numeros

- **AUC** separa ciclos saudaveis (RUL > 125) de degradados (RUL <= 30)
  pelo score bruto, **sem limiar**. E a metrica que compara os detectores
  independentemente da regra de alarme, cujos parametros sao escolhas
  operacionais. A faixa intermediaria fica de fora da conta: nao ha como
  afirmar em que ciclo exato a degradacao comeca.
- **Taxa de deteccao** e a fracao de unidades em que o alarme disparou de
  verdade (ja excluidos os falsos alarmes).
- **Falso alarme** e a fracao de unidades cujo primeiro alarme aconteceu ainda
  na regiao saudavel. E a metrica que mata um detector em producao: uma equipe
  que recebe alarme sem degradacao para de olhar para o painel.
- **Antecedencia** e o RUL no ciclo em que o alarme disparou — quantos ciclos
  a equipe teria para agir. E a metrica de negocio: e o que transforma
  manutencao corretiva em preditiva.
- O `mean_abs_z` nao ajusta modelo nenhum (so a media do |z| entre sensores).
  Existe para dar escala, como o `baseline_mean` no modelo de RUL.

## Contexto da execucao

| | |
|---|---|
| Gerado em | 2026-08-13 19:06 UTC |
| Commit | `0a7a106 (com alteracoes nao commitadas)` |
| Unidades avaliadas | 249 (split `train`, que roda ate a falha) |
| Ciclos | 61.249 |
| Ciclos saudaveis (RUL > 125) | 29.875 |
| Ciclos degradados (RUL <= 30) | 7.719 |
| Ciclos ambiguos (descartados) | 23.655 |
| Sensores | 16 (z-score por regime) |
| Validacao | GroupKFold(5) por `unit_number` |
| Orcamento de falso alarme | 10% das unidades |
