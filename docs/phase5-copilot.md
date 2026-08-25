# Fase 5 — Copiloto de Manutenção

Pergunta em linguagem natural sobre a frota, respondida com ferramentas sobre os
marts do dbt. É a página 4 do painel Streamlit.

```bash
pip install -e ".[dashboard,copilot]"
export ANTHROPIC_API_KEY=...   # ou: ant auth login
streamlit run engineering/dashboard/app.py
```

## A decisão que definiu o resto: não tem RAG

O caminho óbvio era busca semântica nas notas de manutenção. `stg_maintenance_logs`
tem 51.702 registros com um campo `description` — parecia um corpus.

Não é:

| `event_type` | Registros | Descrições **distintas** |
|---|---:|---:|
| inspection | 46.602 | **1** |
| anomaly_detected | 1.736 | **1** |
| failure | 1.682 | **1** |
| repair | 1.682 | **1** |

Quatro strings no total — o gerador sintético escreve uma frase fixa por tipo de
evento. Embeddings em cima disso devolveriam sempre a mesma sentença. Seria um
pgvector decorativo, e o projeto ficaria com um componente que parece
sofisticado e não faz nada.

Havia um caminho honesto: enriquecer o gerador para produzir notas de técnico de
verdade, e então indexá-las. Foi descartado porque estaríamos gerando o corpus
que depois recuperamos — o que é bem menos do que aparenta.

Sem material para RAG, a pergunta virou outra: **como fazer um LLM ser útil
sobre dados numéricos sem ele inventar número?**

## A garantia: todo número tem origem verificada

Um modelo escreve "o RUL previsto é de 47 ciclos" com a mesma fluência esteja o
47 lido ou inventado. Instrução de prompt reduz a frequência; não elimina, e
sobretudo **não permite detectar** quando acontece.

Três camadas, e só a terceira é uma garantia:

**1. O modelo não tem acesso a dado, só a ferramentas.** Cinco funções em
[`tools.py`](../engineering/copilot/tools.py) — consultar ativo, fila,
resumo da frota, comparar com pares, histórico mensal. Nenhuma recebe SQL: os
argumentos são filtros nomeados e a consulta é escrita em Python. SQL gerado por
modelo cria uma classe inteira de defeitos — junta errado, agrega no grão errado
— que não aparece como erro, aparece como número plausível.

**2. O prompt proíbe aritmética própria.** Somar, tirar média ou calcular
porcentagem é exatamente onde erro entra sem aviso. Agregado se pede à
ferramenta, que recalcula as razões a partir das somas brutas usando o mesmo
`kpi.py` do painel — se copiloto e painel divergissem sobre "MTBF da BR02", o
projeto teria dois donos da mesma verdade.

**3. A verificação mecânica**, em [`grounding.py`](../engineering/copilot/grounding.py).
Depois de cada resposta: extrai os números do texto, extrai os números de todos
os resultados de ferramenta da conversa, e reporta os que não têm origem. Não
depende do modelo cooperar.

Um número conta como aterrado se bate exato, se bate arredondado para as casas
que o texto usou, se é uma escala coerente com a unidade escrita (`R$ 118,9
milhões` ← `118935420.5`), ou se está na lista curta de dispensados (anos,
ordinais até 10, o teto de RUL 125).

**Somar dois valores, tirar média e calcular porcentagem não estão na lista** —
são precisamente onde o erro entra, e devem aparecer como não aterrados.

Na interface, o veredito fica abaixo da resposta. Aterrada: uma linha discreta
com a contagem conferida. Não aterrada: um aviso com cada número suspeito e o
trecho onde apareceu.

### O que a verificação NÃO faz

Não confere se o número **certo** foi usado no lugar certo. Trocar o MTBF pelo
MTTR passa, porque os dois vieram de ferramenta. Ela fecha a porta da invenção,
não a da confusão.

Isso está dito aqui, no docstring do módulo e nos testes, porque um leitor que
assume a segunda confia demais no resultado.

## Como isto foi verificado sem chave de API

O ambiente onde o copiloto foi construído não tinha credencial da Anthropic.
Isso é a mesma situação que tornou o Power BI penoso — e a lição de lá foi
aplicada no desenho, não sofrida de novo: **a parte que precisa de rede é uma
função só.**

| Camada | Como é verificada | Testes |
|---|---|---|
| Ferramentas | dados sintéticos + execução contra o Supabase real | 17 |
| Verificação de aterramento | Python puro, sem I/O | 30 |
| Loop do agente | cliente falso que imita o tool runner | 13 |
| Chamada ao modelo | **não verificada** — exige credencial | — |

Os testes do loop cobrem o que importa: se ele junta os resultados, se roda a
verificação, se para no teto de iterações, se sinaliza número inventado. O que
resta sem cobertura é a chamada HTTP em si.

Dois bugs saíram desses testes, e nenhum levantaria exceção em produção:

- **`2024` era lido como `202` + `4`.** O regex de número tinha `*` onde
  precisava de `+` no grupo de milhar, então a primeira alternativa casava três
  dígitos e sobrava um dígito solto — um número fantasma sem origem, que
  dispararia falso alarme em qualquer resposta que citasse um ano.
- **`Decimal` do Postgres não serializa em JSON.** Quebraria a chamada de API
  *depois* de o modelo já ter decidido chamar a ferramenta.

## Modelo e configuração

`claude-opus-5`, com pensamento adaptativo (`thinking: {"type": "adaptive"}`).
Adaptativo porque uma pergunta pode exigir ferramentas encadeadas — *"compare o
pior ativo da BR02 com os pares dele"* precisa de fila → consulta → comparação —
e o modelo precisa planejar a sequência antes de começar.

`budget_tokens` **não** é usado: foi removido nos modelos atuais e enviá-lo
devolve 400. Há teste fixando isso.

O loop usa o tool runner do SDK em vez de um laço manual: ele já faz
requisição → execução → repetição, e escrever isso à mão seria reimplementar
biblioteca. Teto de 8 iterações — sem ele, um modelo em laço consumiria o
orçamento em silêncio.

## Limitações

- **A verificação de aterramento não cobre uso trocado de número** (ver acima).
- **Não há avaliação sistemática.** Não existe conjunto de perguntas com
  resposta esperada, nem juiz calibrado contra rótulos humanos. O próximo passo
  natural da fase é esse, e sem ele "o copiloto responde bem" é impressão, não
  medida.
- **A conversa não tem memória entre sessões.** O histórico vive no
  `session_state` do Streamlit e some ao recarregar.
- **Sem controle de custo por sessão.** Cada pergunta é uma chamada nova, e não
  há orçamento nem limite de gasto configurado.
