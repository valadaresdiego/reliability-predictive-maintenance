# Power BI — projeto PBIP versionado

Entrega de **BI corporativo** da Fase 4, escrita como **código**, não como
binário.

> **Não é a camada principal de visualização.** O painel de trabalho é o
> Streamlit em [`engineering/dashboard/`](../engineering/dashboard/), que roda
> sob teste automatizado — inclusive "as páginas abrem sem erro?", pergunta que
> aqui só se responde abrindo o Desktop na mão.
>
> Este projeto continua no repositório porque Power BI é o que a área de
> manutenção de óleo & gás efetivamente usa, e porque um PBIP versionado
> demonstra algo que o Streamlit não demonstra: modelo semântico, medidas DAX e
> segurança de linha tratados como código revisável.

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
| Modelo semântico (TMDL) | **Completo e validado** — 3 tabelas, 2 relacionamentos, 19 medidas DAX documentadas |
| Conexão ao Supabase | **Verificada** — abre e carrega no Desktop |
| Relatório (PBIR) | **3 páginas, 22 visuais** — validados contra os schemas oficiais |

**O que "validado" significa aqui, e o que não significa.** Os 22 visuais foram
escritos como JSON e conferidos contra os JSON Schemas do PBIR publicados pela
Microsoft — os mesmos que o Desktop usa. Isso garante a **gramática**: campos
obrigatórios, tipos, formato das referências a coluna e medida.

Não garante o **vocabulário**: o schema não sabe se `pivotTable` é um
`visualType` que existe, nem se `Y` é o papel de dados certo para um gráfico de
linha. Esses nomes vêm das capacidades de cada visual, que não são publicadas
como schema. Então a expectativa honesta é: se algum visual vier em branco ou
com campo no lugar errado, é aí — e o conserto é arrastar o campo na GUI, não
depurar JSON.

Duas escolhas de layout que valem registro estão em "As páginas".

## Como abrir

1. Instale o **Power BI Desktop** (Windows).
2. Ative o formato de projeto: *Arquivo → Opções → Recursos de visualização →
   **Power BI Project (.pbip)** salvar como*.
3. Abra `ReliabilityPM.pbip`.
4. Na primeira atualização, confira os parâmetros:
   - `ServerHost` — o host do seu Supabase (o mesmo `SUPABASE_DB_HOST` do `.env`)
   - `DatabaseName` — `postgres`
5. Credenciais: usuário e senha do Postgres, que ficam no cofre local do
   Desktop.

**O que fica versionado, e por quê.** O `ServerHost` commitado é o host do
*pooler* regional do Supabase (`aws-0-<regiao>.pooler.supabase.com`) — um
endereço **compartilhado por todos os projetos daquela região**, que não
identifica o seu. O que identifica é o `project-ref`, e ele vive no **usuário**,
junto com a senha, no cofre do Desktop. Nenhum dos dois entra no repositório.

Também não entra `ReliabilityPM.Report/.pbi/`, que o Desktop cria com o
*binding* de credencial criptografado — já está no `.gitignore`.

### Duas armadilhas de conexão com o Supabase

**O usuário não é `postgres`.** Se o host é o *pooler*
(`aws-0-<regiao>.pooler.supabase.com`), o usuário é `postgres.<project-ref>` —
o mesmo valor de `SUPABASE_DB_USER` no `.env`. Com o host da conexão direta
(`db.<project-ref>.supabase.co`), aí sim é `postgres`. Errar isso dá falha de
autenticação sem nenhuma pista do motivo.

**`O certificado remoto é inválido`.** O Supabase apresenta um certificado
cuja cadeia termina numa **CA própria, auto-assinada** — não numa CA pública.
O Power BI valida a cadeia inteira quando "criptografar conexão" está marcado,
e por isso falha.

Vale entender por que só o Power BI reclama: o `profiles.yml` do dbt usa
`sslmode: require`, que **criptografa mas não valida** a cadeia. Mesma coisa no
`psycopg` da ingestão. O Power BI é o único componente da stack que estava
realmente conferindo o certificado.

A correção é instalar a CA do Supabase:

1. Painel do Supabase → *Project Settings → Database → SSL Configuration →
   Download certificate*.
2. Duplo clique no `.crt` → *Instalar Certificado* → **Usuário Atual** →
   *Colocar todos os certificados no repositório a seguir* → **Autoridades de
   Certificação Raiz Confiáveis**.
3. No Desktop: *Arquivo → Opções e configurações → Configurações da fonte de
   dados* → *Limpar permissões* → reconectar.

**Usuário Atual, não Máquina Local:** instalar uma raiz confiável faz qualquer
certificado assinado por ela passar a ser aceito. Não há razão para estender
isso à máquina inteira.

Desmarcar "criptografar conexão" também destrava, e em dez segundos — ao preço
de mandar credenciais pela internet pública sem proteção. Serve para seguir
montando visual; não para ficar.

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

## As páginas

Construídas, não especuladas — os arquivos estão em
`ReliabilityPM.Report/definition/pages/`. Formatação (cores, títulos,
formatação condicional) foi deixada de fora de propósito: é onde a GUI é
genuinamente melhor, e onde JSON escrito à mão só atrapalha.

### Página 1 — Fila de Manutenção *(a página que responde a pergunta do negócio)*

| Área | Visual | Campos |
|---|---|---|
| Cartões (topo) | Cartão × 4 | `Ativos em Operacao`, `Ativos em P1`, `% da Frota em Alarme`, `Custo dos Ativos em P1` |
| Principal | Tabela | `priority_rank`, `asset_id`, `criticality`, `predicted_rul`, `risk_band`, `anomaly_alarm`, `Custo Total` — ordenada por `priority_rank` |
| Lateral | Segmentação | `plant_code`, `criticality`, `priority_tier` |
| Rodapé | Matriz | linhas `risk_band` × colunas `criticality`, valor `Ativos em Operacao` — **é a matriz de risco, visível** |

Falta aplicar formatação condicional em `risk_band` (crítico → vermelho, alto →
laranja, médio → amarelo, baixo → verde): faz a leitura funcionar sem legenda.
Dois cliques na GUI, e por isso não foi escrita em JSON.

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
| Colunas | `total_cost_preventive` / `_predictive` / `_corrective` — composição do custo |
| Colunas empilhadas | eixo `plant_code`, as três séries de custo |
| Barras | eixo `asset_id`, valor `Custo Total`, ordenado decrescente — os maiores ofensores |

**A rosca virou colunas, e a razão é de modelagem.** Rosca e pizza no Power BI
aceitam **um** campo em Valores mais uma categoria. Os três custos são
**colunas separadas** do mart, não um campo categórico — não há o que colocar
na legenda. Colunas com três valores mostram a mesma composição sem forçar a
ferramenta.

O caminho para ter a rosca de verdade já existe no projeto:
`mart_maintenance_cost_breakdown` tem grão `asset_id × cost_element`, que é
exatamente a forma longa que falta. Trazê-lo para o modelo é uma quarta tabela
com relacionamento por `asset_id` — mudança pequena, mas que altera o modelo
semântico, e por isso não foi feita junto com os visuais.

## Validação

```powershell
powershell -ExecutionPolicy Bypass -File powerbi\validate-model.ps1
```

```
OK: modelo semantico valido
  compatibilityLevel : 1606
  tabelas            : 4
  relacionamentos    : 2
  expressoes (params): 2
  papeis             : 1
  medidas            : 19
```

O script carrega o **mesmo parser que o Power BI Desktop usa** — `TmdlSerializer`,
do pacote oficial AMO/TOM da Microsoft, baixado do nuget.org e mantido em cache
no `TEMP` (nada é commitado). Ele desserializa a pasta `definition/` inteira e
falha exatamente onde o Desktop falharia.

E o relatório:

```
python powerbi/validate-report.py

ok           | ReliabilityPM.Report\definition\pages\fila-de-manutencao\visuals\tabelaFila\visual.json
...
OK: 29 arquivos validos contra os schemas oficiais do PBIR
```

Cada arquivo PBIR declara o próprio `$schema`; o script busca esse schema,
resolve as referências entre eles (`visualContainer` → `semanticQuery`) e
valida. As versões usadas são as que **este** Desktop declara em
`report.json → themeCollection.reportVersionAtImport`: `visualContainer 1.8.0`
e `page 1.3.0`.

Isso importa mais do que parece: escrever TMDL à mão **sem poder testar** custou
quatro rodadas de "abre o Desktop → lê a caixa de erro → corrige uma coisa".
Com o parser rodando localmente, o ciclo passou a ser de segundos, e a última
causa foi encontrada por bisseção automática em vez de tentativa e erro.

| Camada | Verificação | Estado |
|---|---|---|
| Modelo semântico (TMDL) | `TmdlSerializer` oficial | **verde** |
| Relatório (PBIR) | JSON Schemas oficiais, 29 arquivos | **verde** |
| Vocabulário dos visuais | — | não publicado como schema |
| DAX das medidas | — | exige servidor Analysis Services |

As duas lacunas são reais e vale nomeá-las em vez de deixar "validado" soar
mais forte do que é:

- **Vocabulário dos visuais.** O schema aceita qualquer `visualType` e qualquer
  papel de dados, porque `queryState` é um mapa aberto. Se `pivotTable` ou o
  papel `Y` estiverem errados, só o Desktop diz.
- **DAX.** Validar sintaxe de medida precisa de uma instância do Analysis
  Services, não só do parser de metadados. As medidas são simples (`DIVIDE`,
  `CALCULATE`, `SUM`), mas "simples" não é "verificado".

### Armadilhas já encontradas (e corrigidas)

Registradas porque são exatamente o que a documentação não deixa óbvio:

| Erro do Desktop | Causa | Correção |
|---|---|---|
| `Cannot find file 'version.json'` | `definition/version.json` é **obrigatório** no PBIR e faltava | criado |
| `InvalidName ... single-quote character in name must be escaped!` | nomes de relacionamento continham aspas simples (`'Tabela A'_'Tabela B'`) | nomes sem aspas nem espaços (`TabelaA_TabelaB`) |
| `InvalidLineType ... Unexpected line type: Other!` | comentário `//` como linha de TMDL | só `///` (descrição) — ver abaixo |
| `configuração inválida em todos os modos potenciais` | `valueFilterBehavior` exige `compatibilityLevel >= 1606`; o arquivo trazia 1567 | 1606 |

**Nomes de objeto em TMDL:** tabelas, colunas e medidas aceitam nome com espaço
desde que **envolvido** em aspas simples (`table 'Saude do Ativo'`). Mas aspas
*dentro* do nome quebram o parser — e é o que acontece se você compõe um nome de
relacionamento a partir de dois nomes já entre aspas. O Desktop usa GUID ali
justamente para não ter esse problema; nomes legíveis só valem por serem
versionados.

**Comentários em TMDL:** existe `///`, que **não é comentário** — é a
`description` do objeto que vem logo abaixo, e é o que aparece na interface do
Desktop. Comentário solto com `//` não sobrevive ao parser fora de um bloco M.
Por isso todo o racional de modelagem vive neste README, e o que precisa ser
lido *dentro* do Desktop virou `///` na tabela, coluna ou medida
correspondente. As únicas `//` que restam no projeto estão dentro de partições
`= m`, onde são comentário da linguagem M, não do TMDL.

**Sobre o `compatibilityLevel`:** vale a bisseção da tabela acima. `1606` é o
mínimo que aceita `valueFilterBehavior: independent`; abaixo disso o erro não
menciona a propriedade culpada em momento algum — fala em "modos potenciais",
que não tem relação óbvia com a causa.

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

Rode `validate-model.ps1` primeiro: se ele passar, o problema está no
relatório (PBIR/JSON), não no modelo — o que já corta o espaço de busca pela
metade. O Desktop reporta arquivo e linha na mensagem; os erros são
"bloqueantes" justamente para isso.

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
