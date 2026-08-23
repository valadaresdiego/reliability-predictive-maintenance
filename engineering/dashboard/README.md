# Painel Streamlit — camada de visualização

Três páginas sobre os marts do dbt: **Fila de Manutenção**, **Confiabilidade**
e **Custos**.

```bash
pip install -e ".[dashboard]"
streamlit run engineering/dashboard/app.py
```

Precisa do `.env` com as credenciais do Supabase — as mesmas que a ingestão e o
dbt usam.

## Por que Streamlit, com o Power BI já pronto

Os dois ficam, e resolvem coisas diferentes.

O PBIP em [`powerbi/`](../../powerbi/) continua sendo a entrega de **BI
corporativo** — é o formato que a área de manutenção de óleo & gás realmente
usa, e sai do repositório como projeto versionado, não como binário.

O que ele não dá é **verificabilidade**. Construir aquele relatório custou um
ciclo de "escrevo o JSON → alguém abre o Desktop → o erro volta". Aqui o ciclo é
outro:

| Pergunta | Power BI | Streamlit |
|---|---|---|
| Abre sem erro? | abrir o Desktop na mão | `pytest` |
| O filtro funciona? | conferir visualmente | `pytest` |
| O KPI está certo? | ler o DAX | `pytest` |
| O gráfico renderiza? | abrir o Desktop | render local em PNG |

São 42 testes, e eles não são cerimônia: **cada bug listado no fim deste
arquivo foi encontrado por um deles.**

## A regra que sustenta os números

`kpi.py` recalcula toda razão a partir das somas brutas, no recorte que o
usuário filtrou. Nunca tira média de razão já calculada.

Não é preciosismo. Dois ativos:

| Ativo | Operação | Falhas | MTBF |
|---|---|---|---|
| A | 1000 dias | 1 | 1000 |
| B | 10 dias | 10 | 1 |

Média dos MTBF: **500,5**. MTBF real do par: `1010 / 11` = **91,8**. Uma ordem
de grandeza de diferença, sem nenhum aviso na tela. Por isso as colunas de razão
do mart servem para leitura *por ativo*, e o painel reagrega a partir de
`total_uptime_days` e `n_failures_total`.

`--` na tela significa **denominador zero**, não valor zero: um ativo sem falha
registrada não tem MTBF igual a zero, tem MTBF indefinido. Tratar os dois como a
mesma coisa contamina qualquer média adiante.

## Decisões de visualização

Cor foi a **última** decisão, não a primeira.

- **Nenhum gráfico de dois eixos Y.** Disponibilidade e custo mensal são dois
  gráficos separados. Com duas escalas no mesmo plano, o alinhamento entre elas
  é arbitrário e o gráfico sugere uma correlação que o dado não afirma.
- **Criticidade é escala ordenada** (baixa < média < alta), então é uma rampa de
  um tom só. Três cores distintas diriam "categorias sem ordem", que é falso.
- **Contagem no mapa de calor é magnitude** → um tom, claro→escuro, com o número
  escrito em cada célula.
- **Faixa de risco é estado** → paleta de status, sempre com rótulo em texto.
  `sem_previsao` fica em tinta neutra: ausência de previsão não é um nível de
  risco, e pintá-la de verde afirmaria algo que o modelo não disse.
- **Barra de uma série é de um tom só.** Pintar a maior mais escura duplicaria
  no canal de cor o que o comprimento já diz.
- **Toda página tem vista de tabela.** Tooltip nunca é o único caminho até um
  número.

As paletas passaram no validador de contraste e daltonismo nos dois temas,
contra as superfícies reais do Streamlit (`#ffffff` e `#0e1117`) — e foram
revalidadas quando essas superfícies mudaram.

## Bugs que só apareceram porque foi possível olhar

Estão listados porque cada um mudou uma decisão de projeto, e nenhum apareceria
como exceção:

| O que estava errado | Como apareceu | Onde ficou a correção |
|---|---|---|
| `risk_band` assumido em inglês (`low`/`high`), mas a macro dbt emite em **português** (`baixo`/`alto`) | matriz de risco renderizada com uma única linha `null` | `theme.py` + `test_dashboard_theme.py`, que compara o vocabulário com o SQL |
| Junção do mart mensal com o cadastro criava `plant_code_x`/`_y` | filtro deixava de achar a coluna e **devolvia tudo**, sem erro | os marts já trazem o cadastro; nenhuma junção |
| `numpy.int64` dentro de expressão Vega | `Illegal callee type` — gráfico não renderizava | `float()` explícito |
| DataFrame inteiro passado ao Altair | `unsupported type date` (`install_date`) | cada gráfico leva só as colunas que usa |
| `numeric` do Postgres chega como `Decimal` | `unsupported type Decimal` | conversão na leitura, em um lugar só |
| `streamlit run` não põe a raiz no `sys.path` | `ModuleNotFoundError` fora do pytest | bootstrap nos scripts de entrada |
| 497 pontos viravam mancha sólida | visível só ao renderizar | marcador menor, opacidade menor, linhas de mediana para dar quadrante |

Os três primeiros produziriam **números errados em silêncio**. Os outros
quebrariam na cara do usuário.

## Estrutura

| Arquivo | Responsabilidade |
|---|---|
| `app.py` | página 1, Fila de Manutenção |
| `pages/2_Confiabilidade.py` | MTBF, MTTR, disponibilidade, série mensal |
| `pages/3_Custos.py` | composição de custo e ofensores |
| `kpi.py` | razões recalculadas a partir de somas brutas |
| `data.py` | leitura dos marts, com cache |
| `theme.py` | paletas validadas e vocabulário do domínio |
| `charts.py` | construtores Altair |
| `ui.py` | filtros, indicadores, vista de tabela |

## Onde este painel **não** encosta

Não consome a API de [`engineering/api/`](../api/). A divisão é deliberada:
**API = serving de modelo** (`/predict`, que resolve a versão no registry do
MLflow); **painel = leitura analítica** dos marts. A regra de negócio já está no
dbt, então não há lógica a compartilhar — só SQL. Duas formas de ler a mesma
tabela seriam pior do que uma.
