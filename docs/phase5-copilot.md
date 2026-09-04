# Fase 5 — Copiloto de Manutenção

Pergunta em linguagem natural sobre a frota, respondida com ferramentas sobre os
marts do dbt. É a página 4 do painel Streamlit.

Roda com **modelo aberto**: Ollama na máquina, ou a camada gratuita da Groq.

```bash
pip install -e ".[dashboard,copilot]"

# Opção A — local, sem chave e sem custo por token:
ollama pull qwen2.5:14b

# Opção B — nuvem, camada gratuita (chave em console.groq.com/keys):
echo 'GROQ_API_KEY=gsk_...' >> .env

streamlit run engineering/dashboard/app.py
```

Com os dois disponíveis, a página mostra um seletor: a troca não é cosmética —
local não manda dado de operação para fora e leva ~1 min por pergunta; a Groq
responde em segundos e manda. `COPILOT_PROVEDOR=groq` força a escolha fora da
interface, e força a *falhar* se ele não estiver disponível, em vez de cair no
outro em silêncio.

O modelo padrão da Groq é `openai/gpt-oss-120b` — apesar do prefixo, é modelo
**aberto** (peso liberado) rodando na infra deles; nenhuma chamada vai para a
OpenAI. O catálogo da Groq muda: o padrão anterior deste projeto foi aposentado
e passou a devolver 404. Quando isso acontece, o painel pergunta à própria Groq
quais modelos a conta enxerga e lista, em vez de mandar procurar na
documentação.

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

## Dois modelos, o mesmo conjunto de perguntas

As quatro perguntas de exemplo, rodadas contra os dois provedores. O veredito de
aterramento é a métrica — é o único número aqui que não depende de opinião.

| | `qwen2.5:14b` (Ollama, local) | `openai/gpt-oss-120b` (Groq, nuvem) |
|---|---|---|
| Latência por pergunta | 56–93 s | 6,7–21,9 s |
| Estado do ativo | 2/2 aterrado | 1/1 aterrado |
| Fila priorizada | 15/15 aterrado | 24/24 aterrado |
| Resumo da planta | **1/23 sem origem** | **1/42 sem origem** |
| Comparação com pares | 19/19 aterrado | 22/22 aterrado |

Os dois falharam na mesma pergunta, **por motivos diferentes** — e a distinção é
o ponto:

- O `qwen2.5:14b` escreveu `R$ 28.9​48.889,27` para um custo de
  `R$ 28.9​47.889,27`. **Invenção**: um dígito trocado, sem nada no texto que
  denuncie.
- O `gpt-oss-120b` acertou esse mesmo custo, mas escreveu *"MTTR de 35 h mostra
  que o reparo leva cerca de 1,5 dia útil"*. **Aritmética própria**: 35,43 ÷ 24.
  O número não veio de ferramenta nenhuma.

O segundo caso não é alucinação — a conta está certa. É cálculo não autorizado,
e a verificação o marca de propósito: divisão, soma, média e porcentagem feitas
pelo modelo são exatamente onde erro entra sem aviso, então ficam de fora da
lista de transformações legítimas. Um leitor que vê `1,5` marcado e confere que
a conta procede aprendeu algo sobre a resposta; um leitor que nunca vê a marca
não tem como saber qual número foi lido e qual foi calculado.

O modelo maior é melhor no que se esperaria — nenhuma invenção, texto mais
organizado, 3 a 5 vezes mais rápido. O que não muda entre os dois: as
ferramentas, os números que elas devolvem, e a verificação.

## A verificação pegou uma invenção real

Isto não é hipótese. Rodando as quatro perguntas de exemplo contra o
`qwen2.5:14b` local, na pergunta *"como está a planta BR02 no geral?"* o modelo
escreveu:

> Custo total: R$ 28.9**48**.889,27

O valor que a ferramenta devolveu foi **R$ 28.9­47.889,27**. Um dígito trocado no
meio de um número de oito dígitos, R$ 1.000 de diferença, em uma resposta com 23
números — dos quais os outros 22 estavam certos.

Nada no texto sinaliza o erro. A frase é fluente, a ordem de grandeza é
plausível, os números ao redor conferem. Nenhuma revisão humana pega isso, e é
exatamente o modo de falha que torna um copiloto sobre dado numérico perigoso em
vez de útil. A verificação pegou.

Vale dizer o contrapositivo com a mesma clareza: **essa mesma execução produziu
dois falsos alarmes**, e eles eram um bug meu, não do modelo. `R$ 368.001` para
uma mediana de `368000,705` é arredondamento legítimo, mas `_para_float` lia o
ponto como separador de milhar (368001) enquanto `_casas_decimais` lia como três
decimais — as duas funções discordavam sobre o mesmo texto, e a comparação
exigia igualdade impossível. Corrigido, com teste de regressão.

O saldo da execução real: **1 invenção pega, 2 falsos positivos corrigidos**. É
mais informação do que qualquer quantidade de teste com cliente falso daria.

### Trocar de modelo encontrou mais três

Rodar o mesmo conjunto contra o `gpt-oss-120b` expôs bugs que o `qwen2.5:14b`
nunca dispararia — o texto que um modelo escreve depende do modelo, e a
verificação lê texto:

- **O hífen de `EQ-TST-0173` era lido como sinal de menos.** Traiçoeiro porque
  dependia do modelo: o resultado da ferramenta traz o id com hífen comum
  (`-173`), e a Groq escreve com hífen não-separável (U+2011, que `-?` não casa)
  → `+173`. Mesmo ativo, sinais opostos, alarme falso. Com o Ollama passava por
  acidente, porque ele usa hífen comum nos dois lados. Efeito colateral
  bem-vindo da correção: um id **inventado** (`EQ-TST-9999`) agora é sinalizado.
- **Espaço como separador de milhar.** `609 959,33` virava `609` e `959,33`. A
  regra nova exige parte decimal na forma com espaço — sem isso, *"os 3
  primeiros 100 ativos"* viraria `3100`, criando o falso positivo que a regra
  evita.
- **Truncamento não era reconhecido.** O modelo escreveu `368 000,70` para
  `368000,705`, onde o arredondamento correto seria `,71`. Ele cortou as casas
  em vez de arredondar — transformação de apresentação pela mesma razão que o
  arredondamento, e agora tratada como tal.

Nenhum dos três seria encontrado por inspeção. Todos vieram de rodar contra um
modelo diferente e olhar o que ele marcou.

## Modelo aberto muda o desenho, não só o provedor

`qwen2.5:14b` não é um modelo de fronteira, e a diferença aparece no protocolo,
não só na qualidade do texto. Ele erra tool call de maneiras que um modelo grande
não erra. O loop em [`agent.py`](../engineering/copilot/agent.py) tem quatro
defesas, e **nenhuma pode levantar exceção** — cada falha volta ao modelo como
texto de erro que ele consegue corrigir na iteração seguinte:

| Falha do modelo | O que o loop faz |
|---|---|
| `arguments` com JSON malformado | devolve o erro de parsing e pede JSON correto |
| Nome de ferramenta inexistente | devolve a lista das que existem |
| Argumento com nome errado (`plant` em vez de `plant_code`) | devolve o `TypeError` |
| Repetir a mesma chamada em laço | não reexecuta; avisa que o resultado anterior vale |

A quarta é a que mais importa na prática: sem ela, o modelo gasta o teto de
iterações repetindo `resumo_da_frota()` e termina sem responder. Repare que ela
ainda assim **devolve um `role: tool`** para a chamada repetida — toda tool call
precisa de resposta com o mesmo `tool_call_id`, ou a requisição seguinte é
rejeitada.

Há ainda uma armadilha fora do loop, em
[`providers.py`](../engineering/copilot/providers.py): **um modelo sem tool
calling não devolve erro ao receber `tools`** — ele ignora o parâmetro e responde
de cabeça. É o pior resultado possível aqui, porque parece sucesso: texto
fluente, nenhuma chamada, todo número inventado. Por isso a seleção automática lê
as capacidades em `/api/tags` e só escolhe modelo que declare `tools`.

### Configuração

- **Temperatura 0.** A resposta é sobre número de operação industrial; variar a
  formulação não tem valor, e temperatura alta aumenta invenção de número.
- **Teto de 8 iterações**, e na penúltima o loop manda um pedido de fechamento
  **sem as ferramentas na requisição** — é o jeito portável de garantir que a
  última resposta venha em texto em vez de mais uma tool call.
- **O laço é escrito à mão.** O SDK da Anthropic tem um `tool_runner`; o cliente
  OpenAI não tem equivalente. Acabou sendo a decisão certa por outro motivo: as
  quatro defesas acima não caberiam dentro de um runner pronto.

### O que a troca de provedor NÃO tocou

`tools.py` e `grounding.py` saíram intactos da migração — nem um caractere. Os
47 testes desses dois módulos passaram sem edição. Isso não é sorte: é a
evidência de que o provedor estava mesmo isolado atrás de uma costura, e não
espalhado pelo subsistema.

O que mudou foi só o que devia: `agent.py` (o laço), `providers.py` (novo) e
`schema.py` (novo — o SDK da Anthropic gerava o JSON Schema das ferramentas por
decorador; sem ele, é preciso montá-lo a partir da assinatura e do docstring).

## Como isto é verificado

| Camada | Como é verificada | Testes |
|---|---|---|
| Ferramentas | dados sintéticos + execução contra o Supabase real | 17 |
| Verificação de aterramento | Python puro, sem I/O | 42 |
| Geração de schema | assinaturas reais de `tools.py` | 17 |
| Seleção de provedor | `/api/tags` substituído, sem rede | 19 |
| Loop do agente | cliente falso no formato OpenAI | 25 |
| Página do painel | `AppTest`, os dois estados e o seletor | 4 |
| Ponta a ponta | **`qwen2.5:14b` e `gpt-oss-120b` reais, 4 perguntas cada** | manual |

Três bugs saíram desses testes, e **nenhum levantaria exceção em produção**:

- **`2024` era lido como `202` + `4`.** O regex de número tinha `*` onde
  precisava de `+` no grupo de milhar, então a primeira alternativa casava três
  dígitos e sobrava um dígito solto — um número fantasma sem origem, que
  dispararia falso alarme em qualquer resposta que citasse um ano.
- **`_casas_decimais` discordava de `_para_float`** sobre `368.001` (ver acima).
- **Todo tipo de parâmetro virava `"string"` no schema.** `tools.py` usa
  `from __future__ import annotations`, então `inspect.signature` devolve a
  anotação como texto — inclusive `limite: int`, que o modelo passaria entre
  aspas. Corrigido com `eval_str=True`.

O `additionalProperties: false` no schema é da mesma família: sem ele, o modelo
inventa `plant` em vez de `plant_code` e o sintoma é um filtro que não filtrou.


## A avaliacao: numeros em vez de impressao

A maior limitacao declarada desta fase era nao ter medida. Agora tem:
`python -m engineering.copilot.evaluate --ambos` roda 20 perguntas com resposta
esperada e apura tres metricas.

| | `qwen2.5:14b` (local) | `openai/gpt-oss-120b` (Groq) |
|---|---:|---:|
| **Ferramenta certa** | 80,0% | **91,7 – 100,0%** |
| **Respostas aterradas** | 80,0% | **85,0 – 91,7%** |
| **Atribuição certa** | 84,2% | **85,7 – 89,5%** |
| Segundos por pergunta | 38,2 | **12,6 – 15,7** |

A Groq aparece como **faixa de 3 repetições**, o local como número único, e a
assimetria não é descuido: **a Groq não é determinística nem com temperatura 0**
— roteamento de MoE e batching variam entre requisições. Entre duas execuções
seguidas do mesmo conjunto, a atribuição foi de 100% a 78,9% *antes* das
correções de métrica. O `qwen2.5:14b` local repete número a número.

Por isso `--repeticoes N` existe e reporta faixa, não média: apresentar uma
rodada de 20 perguntas como "o número do modelo" seria o mesmo erro que esta
avaliação denuncia — afirmar com confiança o que a evidência não sustenta.

Duas ressalvas sobre esses números, ditas antes de alguém confiar neles:

- **A terceira repetição é parcial** (12 de 20). A camada gratuita da Groq tem
  teto de 200 mil tokens por dia, e este conjunto consome ~80 mil — cabem ~2,5
  execuções. As oito perguntas restantes voltaram 429 e ficaram fora das médias,
  como manda `test_pergunta_que_falhou_sai_das_medias`.
- **n=3 não é amostra.** A faixa diz que a variação existe e é da ordem de 5
  pontos; não diz qual é a média nem o desvio.

As tres metricas medem coisas diferentes, e a terceira e a que nao existia:

1. **Ferramenta certa** -- chamou o que a pergunta pedia. Responder "a planta
   BR02" com `fila_de_manutencao` da numero plausivel e errado.
2. **Aterramento** -- todo numero tem origem em resultado de ferramenta.
3. **Atribuicao** -- o numero certo esta junto do rotulo certo. E o buraco que a
   verificacao de aterramento nunca cobriu: trocar MTBF por MTTR passa nela,
   porque os dois vieram de ferramenta.

### O que a avaliacao encontrou

**O modelo local quebra por completo em 3 das 20 perguntas.** Nao erra o numero:
**responde em tailandes**, sem chamar ferramenta nenhuma.

> คณะกรรมการทำงานของคุณคือการเป็นผู้ช่วยในการบำรุงรักษาแบบทำนายล่วงหน้า...

Sao as tres perguntas mais curtas e diretas do conjunto (`ativo-custo`,
`ativo-disponibilidade`, `ativo-mttr`). Quatro execucoes lidas a olho nunca
teriam encontrado isso -- as quatro perguntas de exemplo que usamos antes por
acaso nao eram curtas. E o argumento inteiro a favor de ter conjunto fixo.

**O erro de digito e reproduzivel.** O `qwen2.5:14b` escreveu de novo
`R$ 28.948.889,27` para um custo de `R$ 28.947.889,27` -- terceira execucao
seguida, mesmo digito. Com temperatura 0 isso e determinismo, nao azar.

**O modelo grande faz aritmetica proibida com desenvoltura.** O `gpt-oss-120b`
respondeu:

> Custo corretivo (55,78 % do total): **R$ 16.146.235,00**
> O valor em reais foi calculado a partir desse percentual.

A conta esta certa e o modelo ate declara o que fez. Ainda assim e o modo de
falha que o prompt proibe e a verificacao existe para pegar -- e pegou. Um
modelo mais capaz nao remove a necessidade da garantia; muda so o tipo de erro.

### O que a avaliacao NAO mede bem

Auditar os casos nao-`certo` mudou a leitura, e por isso o texto de cada
resposta fica gravado no JSON de saida:

- **A unica atribuicao "trocada" do `gpt-oss-120b` e falso positivo.** A
  resposta -- *"no mes mais recente (outubro 2024) foi 100 %"* -- esta certa; a
  janela de busca cortou "2024" ao meio e leu o "20". A atribuicao real dele e
  18/20, com 2 nao verificaveis.
- **`ausente` significa "nao consegui verificar", nao "errado".** Os quatro do
  modelo local sao frase diferente do rotulo esperado: ele escreveu "perdeu uma
  producao de R$ 5.588.302,99" onde o rotulo procurado era "producao perdida".
- **Comparacao nao e atribuivel.** Em *"| MTBF | 258,70 | 257,73 |"* cada rotulo
  carrega dois valores legitimos, e proximidade nao decide. `planta-vs-frota`
  por isso mede so ferramenta e aterramento.
- **O aterramento marca identificador vindo da pergunta.** Perguntar pela planta
  "XX99" faz o `99` da resposta aparecer como numero sem origem, nos dois
  modelos. E falso positivo conhecido, ainda nao corrigido.

### Como a metrica de atribuicao foi construida -- e o risco disso

Ela foi corrigida quatro vezes olhando os dados, o que e um risco metodologico
real: ajustar a regua ate ela dizer o que se quer. O que sustenta cada mudanca e
ter um MECANISMO nomeavel, e nao um numero que parecia alto demais:

| Defeito | Mecanismo | Sintoma |
|---|---|---|
| So olhava depois do rotulo | em pt-BR a contagem vem antes ("62 ativos") | toda contagem saia errada |
| Digitos de identificador | `EQ-TST-0173` a 10 chars do rotulo, o `4,61` a 48 | resposta certa marcada errada |
| Decidia na 1a ocorrencia | `**MTBF (Mean Time...)**: O MTBF e de 328.5` | cabecalho vencia a frase |
| Rotulo generico "ativos" | casa "em operacao", "em alarme", "a maior parte dos" | atribuicao virava sorteio |

A primeira sozinha inflava a "atribuicao trocada" para 56% e 35% -- numeros que
eu quase publiquei como falha dos modelos. O que impediu foi guardar o texto das
respostas: dois modelos diferentes errando exatamente o mesmo tipo de fato nao
era coincidencia, era a regua torta.

E a correcao nao virou anistia: `test_contagem_antes_errada_e_pega` fixa que
contagem errada continua sendo pega, e ao repontuar os textos salvos a maioria
das marcacoes ficou onde estava.

Duas correcoes foram no CONJUNTO, nao na regua, porque o defeito era a pergunta:
`mensal` pedia "a disponibilidade mensal recente" e esperava um mes (o modelo
lista seis); `planta-vs-frota` perdeu os fatos esperados pela ambiguidade acima.

## Limitações

- **A verificação de aterramento não cobre uso trocado de número** (ver acima).
- **A atribuição tem falso positivo residual** (~5%), e `ausente` não distingue
  "o modelo não disse" de "eu não soube procurar". Os números acima devem ser
  lidos com a auditoria ao lado, não sozinhos.
- **Não há juiz calibrado contra rótulos humanos.** As três métricas são
  determinísticas, o que é uma força (reprodutíveis, sem custo de modelo) e um
  limite: nada aqui mede se a resposta é *útil*, só se é correta e rastreável.
- **Modelo local é lento.** ~60–90 s por pergunta com `qwen2.5:14b` nesta
  máquina, contra 7–22 s no `gpt-oss-120b` da Groq. A escolha é entre latência e
  o dado de operação não sair da rede, e está exposta no painel por isso.
- **A conversa não tem memória entre sessões.** O histórico vive no
  `session_state` do Streamlit e some ao recarregar.
- **A qualidade da resposta depende do modelo.** As ferramentas e a verificação
  são as mesmas; o que varia é o texto e a frequência de invenção. Trocar de
  modelo é mudar uma variável de ambiente, e o veredito de aterramento continua
  medindo a diferença.
