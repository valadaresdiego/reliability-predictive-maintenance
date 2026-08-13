# Resultados — agrupamento de modos de falha (C-MAPSS FD004)

<!-- ARQUIVO GERADO por engineering/ml/fault_modes_report.py. Nao editar a mao:
     rode `make cluster-fault-modes` para atualizar. A narrativa (por que nao ha
     classificacao supervisionada, como a assinatura e construida e o que o
     resultado permite afirmar) fica em docs/phase3-anomaly.md. -->

## O limite, antes dos numeros

O FD004 e documentado com **2 modos de falha**, mas o
rotulo **nao existe nos arquivos**. Nao ha verdade de referencia para treinar
nem para medir acuracia — entao aqui nao se classifica modo de falha, se
**agrupa assinatura de degradacao** e se testa se o agrupamento sobrevive a
validacao sem rotulo.

## Veredito

**Os 2 grupos se sustentam.** A silhueta observada (0,674) supera o percentil 95 do nulo de nuvem unica (0,464), e a particao e estavel sob subamostragem (ARI medio 1,000). A leitura defensavel e que a assinatura de degradacao **e consistente com os 2 modos de falha documentados do FD004** -- e nao que cada unidade foi classificada corretamente, afirmacao que exigiria um rotulo que o dataset nao entrega.

## Os tres testes

| Teste | Valor | Referencia |
|---|---:|---|
| Silhueta (k=2) | 0,674 | nulo de nuvem unica: media 0,435, p95 0,464 |
| Estabilidade (ARI medio) | 1,000 | >= 0,750 para particao confiavel |
| Tamanhos dos grupos | c0=101, c1=148 | grupo degenerado indicaria corte arbitrario |

### Silhueta por k

| k | Silhueta |
|---:|---:|
| 2 (documentado) | 0,674 |
| 3 | 0,726 ← melhor |
| 4 | 0,669 |
| 5 | 0,637 |

**A silhueta prefere k=3 (0,726) ao k documentado (0,674).** Isso precisa ser dito, nao contornado — o k aqui vem da documentacao do dataset, e nao da tabela, entao a tabela e livre para discordar.

A pergunta certa nao e qual k tem a maior silhueta, e sim se o k maior **contradiz** ou **subdivide** os 2 modos.

Ele subdivide: cada grupo do k=3 cai em um unico grupo do k=2 com pureza minima de 100,0%. A particao mais fina esta **aninhada** na mais grossa, o que e o comportamento esperado quando um dos modos tem sub-padroes (severidade, ritmo de degradacao) — e nao um terceiro modo competindo com os 2 documentados.

## Quais sensores separam os grupos

Esta e a parte que da sentido fisico ao resultado. HPC e Fan sao componentes
distintos da turbina e afetam sensores distintos, entao os grupos precisam
divergir em **quais** sensores dominam o desvio — nao apenas na intensidade dele.

| Sensor | Cluster 0 | Cluster 1 | Separacao |
|---|---:|---:|---:|
| `s15_z` | -0,231 | 0,228 | 0,459 |
| `s12_z` | 0,348 | -0,084 | 0,432 |
| `s7_z` | 0,338 | -0,091 | 0,429 |
| `s21_z` | 0,168 | -0,209 | 0,377 |
| `s20_z` | 0,166 | -0,209 | 0,375 |
| `s10_z` | 0,291 | -0,029 | 0,320 |

Os valores sao componentes do vetor de assinatura **normalizado**, ou seja
direcao de desvio, nao magnitude. Sinais opostos entre os grupos no mesmo
sensor sao o achado mais forte possivel aqui: significam que os dois modos
empurram aquela leitura em direcoes contrarias.

## Contra-teste: os grupos sao regime disfarcado?

Fracao media dos ciclos de cada unidade passados em cada condicao operacional,
por grupo. A comparacao e feita sobre a exposicao e nao sobre o "regime
dominante" de cada motor: no FD004 toda unidade passa pelos 6 regimes, entao o
regime dominante e quase o mesmo rotulo para a frota inteira — um contra-teste
que nunca acusaria nada.

| Regime operacional | Cluster 0 | Cluster 1 |
|---|---:|---:|
| `0|0.00|100` | 15,1% | 15,1% |
| `10|0.25|100` | 15,1% | 14,9% |
| `20|0.70|100` | 14,9% | 14,8% |
| `25|0.62|60` | 14,8% | 15,0% |
| `35|0.84|100` | 15,0% | 15,0% |
| `42|0.84|100` | 25,1% | 25,2% |

Os grupos voaram praticamente as mesmas condicoes: a maior diferenca de exposicao a um mesmo regime e de 0,2%. E o resultado desejado — os grupos **nao** sao regime disfarcado, e a normalizacao por regime feita no dbt cumpriu o papel dela.

## Vida util por grupo

| Cluster | Unidades | Vida media (ciclos) |
|---|---:|---:|
| 0 | 101 | 294 |
| 1 | 148 | 213 |

Grupos com vidas medias muito diferentes sugerem que os modos degradam em
ritmos distintos — informacao operacional util, e um sinal a mais de que a
particao nao e arbitraria.

## Contexto da execucao

| | |
|---|---|
| Gerado em | 2026-08-13 19:11 UTC |
| Commit | `0a7a106 (com alteracoes nao commitadas)` |
| Unidades agrupadas | 249 (split `train`, que roda ate a falha) |
| Unidades descartadas | 0 (sem regiao saudavel observavel) |
| Sensores na assinatura | 16 (z-score por regime) |
| Janela de fim de vida | ultimos 20 ciclos |
| Linha de base saudavel | RUL > 125 |
| Reamostragens (estabilidade) | 200 a 80% das unidades |
| Sorteios do nulo | 200 |

A atribuicao por unidade esta em
[`fault-mode-clustering-assignments.csv`](fault-mode-clustering-assignments.csv) — util para cruzar com o erro do modelo de
RUL e verificar se um dos modos e sistematicamente mais dificil de prever.
