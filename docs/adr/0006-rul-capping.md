# 0006 — Teto (capping) do RUL em 125 ciclos

**Status:** Aceita

## Contexto

O alvo natural da Fase 3 é `cycles_to_failure_estimate`: quantos ciclos faltam
até a falha. No FD004 ele vai de 0 a 553.

O problema é que a degradação de uma turbina **não é observável no início da
vida**. Um motor com 400 ciclos restantes e outro com 300 têm leituras de sensor
praticamente idênticas — o sinal só emerge perto do fim. Treinar contra o RUL
cru faz duas coisas ruins:

1. A maior parte do erro quadrático vem de exemplos que são fisicamente
   impossíveis de acertar, então o gradiente é dominado por ruído.
2. O modelo é empurrado a "explicar" diferenças que não existem nos dados,
   piorando justamente a região que importa (RUL baixo, quando a manutenção
   precisa agir).

## Decisão

Aplicar um teto linear por partes: `rul_capped = least(rul_raw, 125)`. O valor
125 é a convenção consolidada na literatura do C-MAPSS, o que mantém as métricas
comparáveis com trabalhos publicados.

O capping é feito em **dbt** (`mart_ml_features_cmapss`, parametrizado pela var
`cmapss_rul_cap`), não escondido dentro do código de treino, e as duas colunas
são expostas:

- `rul_raw` — valor original, preservado para análise;
- `rul_capped` — alvo de regressão.

`assert_rul_cap_is_respected` verifica a invariante no build.

## Consequências

- As métricas ficam comparáveis com a literatura do C-MAPSS, mas **não** são
  comparáveis com um modelo treinado sem cap — qualquer comparação precisa
  declarar o valor usado.
- O modelo não distingue "faltam 300 ciclos" de "faltam 200": ambos são 125.
  Isso é aceitável e até desejável para o caso de uso (priorizar manutenção),
  mas significa que o modelo não serve para planejamento de longo prazo.
- Mudar o teto é editar uma var no `dbt_project.yml` e reconstruir — não exige
  tocar no código de treino.
