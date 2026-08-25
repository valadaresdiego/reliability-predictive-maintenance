# 0008 — Só famílias tabulares são promovidas para servir

**Status:** Aceita

## Contexto

A política de promoção ([`promotion.py`](../../engineering/ml/promotion.py))
escolhe qual modelo vai para o Model Registry. Depois de uma auditoria, ela
passou a decidir pelo score de **validação cruzada** em vez do de teste — usar a
métrica de teste para escolher e depois publicá-la torna o número do vencedor
otimista por construção.

Essa correção mudou o resultado. Sob o critério novo, o `lstm` fica **28% à
frente** do melhor modelo tabular no score assimétrico do C-MAPSS por unidade
(7,82 contra 10,02). Sob o critério antigo, a distância aparecia como 4,4% —
dentro da tolerância de 5% — e um modelo tabular era promovido "por empate
prático".

Os 28% não cabem em tolerância nenhuma. A escolha passou a ser explícita: servir
o `lstm` ou assumir que não vamos servi-lo.

O custo de servi-lo é concreto. [`score.py`](../../engineering/ml/score.py)
pontua a frota a partir de **uma linha por ativo** — o último ciclo lido. Um
modelo sequencial precisa de uma **janela de 30 ciclos por ativo**, o que exige
manter histórico recente disponível no momento da predição e faz reprocessar um
ativo isolado deixar de ser trivial. A função `_score_rul` recusa esse caso de
propósito, para quebrar alto em vez de adivinhar um reshape.

## Decisão

Declarar a restrição operacional **separada da tolerância de score**:

```python
FAMILIAS_SERVIVEIS = (TABULAR,)
```

`select_serving_model` aplica os passos nesta ordem:

1. Descartar o que a inferência não sabe servir — restrição de engenharia.
2. Ordenar o que sobrou pelo score de validação cruzada.
3. Entre os praticamente empatados, o mais barato de operar.

O passo 1 vem primeiro. Se viesse depois, um modelo servível poderia ser
descartado por estar fora da tolerância em relação a um modelo que nunca poderia
ser promovido — e a execução terminaria sem candidato.

O relatório gerado passa a reportar **duas coisas**: qual foi o melhor modelo da
execução e qual está servindo, com o motivo da diferença.

## A alternativa rejeitada

Alargar `SERVING_SCORE_TOLERANCE` até o `lstm` cair fora produziria exatamente a
mesma escolha, com uma linha a menos de código. Foi rejeitada porque **mente**:

- A tolerância significa "estes modelos são equivalentes na prática". Com 28% de
  diferença, isso é falso.
- Esconderia uma decisão de **engenharia** atrás de um número de **qualidade**,
  e o relatório passaria a afirmar equivalência onde há uma limitação de
  infraestrutura.
- Tornaria a restrição invisível. Ninguém saberia que basta implementar
  inferência sequencial para a decisão mudar.

O projeto já tratou a tolerância como regra auditável e não como preferência
aplicada caso a caso; usá-la para produzir um resultado desejado a transformaria
justamente naquilo.

## Consequências

**Positivas**

- A distinção entre "melhor modelo" e "modelo servido" fica explícita no código
  e no relatório. Quem lê não conclui que o promovido foi o melhor.
- A restrição é uma chave, não um hardcode: acrescentar `SEQUENCE` à tupla faz a
  decisão mudar sozinha. Há teste cobrindo exatamente isso.
- A política falha alto quando nenhum modelo é servível, em vez de promover em
  silêncio algo que a inferência não roda.

**Negativas, e reais**

- **Estamos servindo um modelo 28% pior** na métrica que penaliza previsão
  atrasada — ou seja, na métrica que representa turbina falhando antes da equipe
  chegar. Isso é uma dívida, não uma otimização, e está registrada como tal.
- A restrição pode envelhecer em silêncio: se a inferência sequencial for
  implementada e ninguém atualizar a tupla, o projeto continuará servindo o
  modelo pior sem motivo. A mensagem de erro de `select_serving_model` cita essa
  hipótese, mas ela não é detectável automaticamente.

**Como sair dela**

Implementar inferência sequencial em `_score_rul`: montar uma janela de 30
ciclos por ativo a partir de `mart_ml_features_cmapss` (o
`build_sequence_dataset` já produz exatamente isso para o conjunto de teste) e
despachar pela família do modelo carregado. Feito isso, acrescentar `SEQUENCE` a
`FAMILIAS_SERVIVEIS`.
