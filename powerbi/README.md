# Power BI — projeto PBIP versionado

Camada de visualização da Fase 4, escrita como **código**, não como binário.

## Por que PBIP e não `.pbix`

O `.pbix` é um container binário: não tem diff, não tem merge, não tem revisão
em PR. Seria o único artefato opaco de uma plataforma inteira construída sobre
"regra de negócio versionada e testável" — e logo na camada que o negócio
efetivamente vê.

O formato **PBIP** é texto:

| Pasta | Conteúdo |
|---|---|
| `ReliabilityPM.SemanticModel/` | **TMDL** — tabelas, relacionamentos, medidas DAX, formatação |
| `ReliabilityPM.Report/` | **PBIR** (JSON) — páginas e visuais |

## Estado deste projeto — leia antes de abrir

| Parte | Estado |
|---|---|
| Modelo semântico (TMDL) | **Completo** — 3 tabelas, 2 relacionamentos, 19 medidas DAX documentadas |
| Relatório (PBIR) | **Uma página em branco**, deliberadamente |

**Por que o relatório está vazio, sendo honesto:** não tenho como abrir o Power
BI Desktop para verificar se um arquivo PBIR escrito à mão renderiza. Escrever
visuais às cegas produziria, com boa probabilidade, um relatório que o Desktop
se recusa a abrir — e, pior, a falha bloquearia também o modelo semântico, que
esse sim está sólido. Uma página vazia mantém o projeto **abrindo** e deixa os
visuais para onde a GUI é genuinamente melhor: arrastar campo e ajustar layout.

A especificação das páginas está abaixo. Montar leva minutos, porque toda a
lógica já está nas medidas.

## Como abrir

1. Instale o **Power BI Desktop** (Windows).
2. Ative o formato de projeto: *Arquivo → Opções → Recursos de visualização →
   **Power BI Project (.pbip)** salvar como*.
3. Abra `ReliabilityPM.pbip`.
4. Na primeira atualização, informe os parâmetros:
   - `ServerHost` — o host do seu Supabase (o mesmo `SUPABASE_DB_HOST` do `.env`)
   - `DatabaseName` — `postgres`
5. Credenciais: usuário e senha do Postgres. **Nada disso é commitado** — os
   parâmetros trazem apenas placeholders, e as credenciais ficam no cofre local
   do Desktop.

> **Conector:** o Power BI usa o provedor PostgreSQL (Npgsql). Se o Desktop
> pedir, instale-o. Para *refresh agendado* no Power BI Service a partir de um
> Postgres externo, normalmente é necessário um **gateway** — configuração de
> ambiente, não deste repositório.

## O modelo

```
Confiabilidade por Ativo (497)          <- dimensão: planta, tipo, criticidade
        │  1                                 + KPIs e somas brutas da Fase 2
        ├──────────► Saúde do Ativo (248)    <- risco da Fase 3 + prioridade
        └──────────► Confiabilidade Mensal   <- série temporal
```

Três decisões de modelagem que valem explicação:

**1. Sem duplicar colunas entre tabelas.** `mart_asset_health` traz planta,
criticidade e os KPIs de confiabilidade por conveniência do SQL, mas aqui eles
são descartados na consulta M e chegam pelo relacionamento. Dois caminhos para
o mesmo campo criam ambiguidade de filtro — e o sintoma é um total que muda
conforme o visual selecionado.

**2. Relacionamentos de direção simples.** Bidirecional resolveria alguns
visuais sem esforço e abriria caminho de filtro ambíguo assim que uma quarta
tabela entrasse.

**3. As colunas de razão estão ocultas.** `mtbf_days`, `mttr_hours`,
`availability_pct`, `failure_rate_per_year` e `cost_per_downtime_hour` **não
são aditivas**: somá-las ou tirar média entre ativos dá um número errado, e
errado em silêncio. Ficam ocultas para que ninguém as arraste para um cartão de
total. Use as medidas — elas recalculam a razão a partir das somas brutas, que
é o que faz o total da planta bater com a soma dos ativos.

## Medidas

Nenhuma medida reimplementa regra que o dbt já possui. Faixa de risco,
prioridade e RUL chegam prontos. O DAX faz só o que só ele pode fazer:
recalcular razões na agregação que o usuário escolheu no visual.

| Grupo | Medidas |
|---|---|
| Frota | `Ativos em Operacao`, `Ativos em Alarme`, `% da Frota em Alarme`, `Ativos em P1`, `Ativos em Risco Critico` |
| Risco | `RUL Previsto Mediano`, `Menor RUL Previsto`, `Antecedencia Media do Alarme` |
| Confiabilidade | `MTBF (dias)`, `MTTR (horas)`, `Taxa de Falha (por ano)`, `Disponibilidade Mensal %`, `Disponibilidade Media por Ativo %` |
| Custo | `Custo Total`, `Custo Corretivo`, `% Custo Corretivo`, `Custo por Hora Parada`, `Custo dos Ativos em P1`, `Producao Perdida` |

Duas merecem atenção especial, e as descrições no TMDL explicam por quê:

- **`Disponibilidade Media por Ativo %`** é a média simples entre ativos, **não**
  a disponibilidade da frota. O nome é longo de propósito: é o que impede
  alguém de colocá-la num cartão de "disponibilidade da planta". Para o número
  correto em qualquer agregação use `Disponibilidade Mensal %`, que recalcula a
  partir de horas paradas e dias observados.
- **`Custo por Hora Parada`** usa custo corretivo no numerador, enquanto o mart
  usa custo de *breakdown*. Nos dados atuais coincidem, porque toda ordem
  corretiva é breakdown. Se essa regra mudar, a medida passa a superestimar.

## Especificação das páginas

### Página 1 — Fila de Manutenção *(a página que responde a pergunta do negócio)*

| Área | Visual | Campos |
|---|---|---|
| Cartões (topo) | Cartão × 4 | `Ativos em Operacao`, `Ativos em P1`, `% da Frota em Alarme`, `Custo dos Ativos em P1` |
| Principal | Tabela | `priority_rank`, `asset_id`, `criticality`, `predicted_rul`, `risk_band`, `anomaly_alarm`, `Custo Total` — ordenada por `priority_rank` |
| Lateral | Segmentação | `plant_code`, `criticality`, `priority_tier` |
| Rodapé | Matriz | linhas `risk_band` × colunas `criticality`, valor `Ativos em Operacao` — **é a matriz de risco, visível** |

Na tabela, formatação condicional em `risk_band` (crítico → vermelho, alto →
laranja, médio → amarelo, baixo → verde) faz a leitura funcionar sem legenda.

### Página 2 — Confiabilidade

| Visual | Campos |
|---|---|
| Cartões | `MTBF (dias)`, `MTTR (horas)`, `Disponibilidade Mensal %`, `Taxa de Falha (por ano)` |
| Linha | eixo `year_month`, valores `Disponibilidade Mensal %` e `Custo Total` |
| Barras | eixo `plant_code`, valor `MTBF (dias)` |
| Dispersão | X `MTBF (dias)`, Y `Custo por Hora Parada`, detalhe `asset_id`, tamanho `Producao Perdida` |

### Página 3 — Custos

| Visual | Campos |
|---|---|
| Cartões | `Custo Total`, `% Custo Corretivo`, `Producao Perdida` |
| Rosca | `total_cost_preventive` / `_predictive` / `_corrective` |
| Barras empilhadas | eixo `plant_code`, séries por tipo de custo |

## Validação

O que **está** verificado: todos os JSON são válidos, e a estrutura segue os
arquivos obrigatórios do formato PBIR conforme
[a documentação da Microsoft](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-report)
— `definition/version.json`, `definition/report.json`, `definition/pages/` com
uma pasta por página e `page.json` dentro, além do `definition.pbir` com
`version: "4.0"` (que é o que habilita PBIR em vez de PBIR-Legacy).

O que **não está**: se o Power BI Desktop abre sem reclamar. Não tenho como
executar uma GUI Windows.

### Armadilhas já encontradas (e corrigidas)

Escrever PBIP à mão sem poder testar rendeu estes tropeços — registrados porque
são exatamente o que a documentação não deixa óbvio:

| Erro do Desktop | Causa | Correção |
|---|---|---|
| `Cannot find file 'version.json'` | `definition/version.json` é **obrigatório** no PBIR e faltava | criado |
| `InvalidName ... single-quote character in name must be escaped!` | nomes de relacionamento continham aspas simples (`'Tabela A'_'Tabela B'`) | nomes sem aspas nem espaços (`TabelaA_TabelaB`) |

**Nomes de objeto em TMDL:** tabelas, colunas e medidas aceitam nome com espaço
desde que **envolvido** em aspas simples (`table 'Saude do Ativo'`). Mas aspas
*dentro* do nome quebram o parser — e é o que acontece se você compõe um nome de
relacionamento a partir de dois nomes já entre aspas. O Desktop usa GUID ali
justamente para não ter esse problema; nomes legíveis só valem por serem
versionados.

Também foram simplificados, por precaução e por serem cosméticos: formatos de
moeda com escape (`\R$ #,0.00`) e o formato de booleano com aspas duplicadas.
A formatação de moeda pode ser definida no Desktop depois.

**Sobre `definition/version.json`:** o valor é `2.0.0`, confirmado contra um
projeto gerado pelo Power BI Desktop (julho/2026). Não é o mesmo número do
`version: "4.0"` do `definition.pbir` — são versionamentos independentes, e
supor que coincidiam custou uma tentativa. Os dois convivem assim:

| Arquivo | Campo | Valor | O que versiona |
|---|---|---|---|
| `definition.pbir` | `version` | `4.0` | formato do projeto (4.0+ habilita PBIR) |
| `definition/version.json` | `version` | `2.0.0` | schema da definição do relatório |

### Se ainda falhar

O Desktop reporta arquivo e linha na mensagem — os erros são "bloqueantes"
justamente para isso.

**Referência garantida, em 30 segundos:** no Desktop, *Arquivo → Novo*, depois
*Salvar como* → tipo **Power BI project (.pbip)** em uma pasta temporária. Isso
gera um PBIP mínimo e válido **para a sua versão exata**, e comparar os arquivos
dele com os daqui resolve divergências de schema de uma vez — em vez de uma
correção por tentativa. Foi assim que o `2.0.0` acima foi confirmado.

Se o relatório continuar não abrindo, o **modelo semântico não depende dele**:
a pasta `ReliabilityPM.SemanticModel/` abre sozinha no Tabular Editor ou pela
vista TMDL do Desktop.

## Próximo passo natural

Com um workspace real disponível, o **Power BI Modeling MCP Server** da
Microsoft permite editar e validar este mesmo modelo contra o Desktop ou o
Fabric por linguagem natural — a partir dos arquivos PBIP que já estão aqui.
