# Fase 3 — Detecção de anomalia e modos de falha

O [modelo de RUL](phase3-ml.md) responde **quanto** falta. Este documento cobre
as outras duas perguntas que a operação faz sobre o mesmo motor:

| Pergunta | Resposta | Status |
|---|---|---|
| Quanto falta? | Regressão de RUL | [resultados](ml-results/rul-model-results.md) |
| Algo mudou agora? | Detecção de anomalia | [resultados](ml-results/anomaly-detection-results.md) |
| Que tipo de falha? | Agrupamento de assinatura | [resultados](ml-results/fault-mode-clustering.md) — **com ressalva importante** |

As três consomem exatamente a mesma tabela, `mart_ml_features_cmapss`. Isso não
é economia de esforço: é o que garante que as três estejam falando do mesmo
motor, no mesmo regime, com a mesma normalização.

---

## O rótulo que **não** foi usado

O projeto tem um evento `anomaly_detected` em `maintenance_logs`. Ele **não**
alimenta nada aqui, e a razão importa mais que a decisão.

A regra que o gera está em
[engineering/synthetic/generators/lifecycle.py](../engineering/synthetic/generators/lifecycle.py):

```python
anomaly_lead = rng.integers(20, 40)
anomaly_cycle = run_length - anomaly_lead
```

É um sorteio aleatório ancorado no ponto de falha. Carrega **zero** informação
dos sensores. Um modelo treinado contra ele aprenderia a adivinhar um offset
aleatório — e o resultado pareceria razoável, porque o alvo *correlaciona* com o
fim da vida sem *derivar* dele. É exatamente o tipo de vazamento que passa
despercebido.

Além disso violaria a fronteira do [ADR 0005](adr/0005-synthetic-failure-history.md):
telemetria é real (NASA C-MAPSS), histórico de manutenção é sintético, e o
segundo nunca entra em feature nem em alvo do primeiro.

---

## Detecção de anomalia

### Por que é viável aqui

O habilitador está na camada de features, não no algoritmo: `mart_ml_features_cmapss`
entrega **z-score por regime operacional**. Sem isso, qualquer detector
dispararia a cada troca de condição de voo — o FD004 tem 6 regimes, e o mesmo
sensor tem escalas completamente diferentes entre eles. O detector estaria
detectando *mudança de regime*, não degradação.

Vale sublinhar o que esse fato diz sobre a ordem das fases: o trabalho que torna
a detecção possível foi feito no dbt, antes de existir qualquer detector.

### De onde vem o rótulo de avaliação

Da estrutura do dataset, não de um campo. As unidades do split `train` rodam
**até a falha**, então o RUL de cada ciclo é conhecido. Isso dá uma partição
defensável:

| Faixa | Rótulo | Justificativa |
|---|---|---|
| RUL > 125 | saudável | Mesmo limiar do teto de RUL ([ADR 0006](adr/0006-rul-capping.md)), pela mesma razão: cedo demais na vida a degradação não é observável nos sensores. |
| RUL ≤ 30 | degradado | Perto o suficiente da falha para o sinal existir. |
| entre os dois | **descartado** | Não há como afirmar em que ciclo exato a degradação começa. Fixar uma linha ali inflaria ou afundaria a métrica conforme a escolha. |

**Sendo explícito sobre o que isso não é:** não é um rótulo de anomalia
independente — é uma reescrita do RUL. Ele mede se o detector reencontra o fim
de vida que já conhecemos. O valor está em fazê-lo **sem prever RUL**, com um
modelo ajustado apenas no que é saudável: em um ativo real sem histórico de
falha, é o único dos três modelos que ainda seria treinável.

### Os quatro detectores

| Detector | Ideia | Por que está na comparação |
|---|---|---|
| `mean_abs_z` | Média do \|z\| entre sensores. Não ajusta nada. | Piso, como o `baseline_mean` do RUL. Se um detector treinado não superá-lo, a normalização do dbt já resolvia sozinha e o modelo não paga o próprio custo. |
| `mahalanobis` | Distância ao centro da nuvem saudável, corrigida pela covariância. | Os sensores do C-MAPSS são fortemente correlacionados. Desvio de 2σ em dois sensores que sempre andam juntos é normal; o mesmo desvio em direções opostas não é. Só a covariância enxerga a diferença. |
| `pca_residual` | Erro de reconstrução de uma PCA ajustada no saudável. | Em condição nominal os 16 sensores vivem num subespaço de poucas dimensões. Degradação empurra a leitura para *fora* dele. É a versão linear e barata do autoencoder da literatura. |
| `isolation_forest` | Isolamento por particionamento aleatório. | Não assume forma nenhuma para a nuvem saudável — contraponto não-paramétrico aos dois anteriores, que presumem estrutura elipsoidal/linear. |

Ledoit-Wolf em vez de covariância amostral no Mahalanobis: com 16 sensores
colineares a matriz fica mal condicionada e a inversa amplifica direções de
variância quase nula até o score virar ruído.

### Da pontuação ao alarme

Score alto em um ciclo não é motivo para abrir ordem de manutenção — ruído de
sensor produz picos isolados o tempo todo. Degradação real é **persistente**:

1. **EWMA** (α = 0,15) sobre o score, causal — cada ponto só vê o próprio passado.
2. **Limiar** no quantil 0,99 da distribuição de scores saudáveis das unidades de ajuste.
3. **Persistência**: 5 ciclos consecutivos acima do limiar.

O alarme é creditado ao **último** ciclo da sequência, não ao primeiro: só ali a
persistência está confirmada, e é ali que ele dispararia em produção. Creditar o
primeiro inflaria a antecedência com ciclos que o operador ainda não teria visto.

### Protocolo

`GroupKFold` por unidade. A linha de base **e o limiar** são ajustados nas
unidades do fold e as métricas saem das que ficaram de fora. Calibrar o limiar
no conjunto de avaliação produziria uma taxa de falso alarme fictícia — é o
vazamento mais fácil de cometer aqui, porque o limiar não parece um parâmetro
treinado.

### O critério de escolha

Não é AUC. AUC mede ordenamento de ciclos; o que decide entrada em produção é o
par **quanto aviso dá × quantas vezes mente**. Um detector que avisa 80 ciclos
antes mas dispara em metade da frota saudável é ignorado pela equipe em uma
semana, e a partir daí vale zero.

Por isso o falso alarme entra como **restrição** (orçamento de 10% das unidades),
não como termo de uma soma ponderada, e a antecedência decide entre os que
passam. A lógica está em `select_best()`, e o relatório publica os dois rankings
quando divergem.

**→ [ml-results/anomaly-detection-results.md](ml-results/anomaly-detection-results.md)**

---

## Modos de falha: o que dá e o que não dá

### A pegadinha

O FD004 é documentado com **2 modos de falha** (degradação do HPC e degradação
do Fan) além das 6 condições operacionais. Mas o rótulo **não está nos
arquivos**: `raw.cmapss_cycles` tem `unit_number`, `time_in_cycles`, 3
`op_setting` e 21 `sensor`, e nada mais. Os dois modos são uma propriedade de
*como a NASA gerou* a simulação, não um dado entregue.

Consequência direta:

- **Classificação supervisionada de tipo de falha é impossível** com os dados
  como estão. Não há verdade de referência nem para treinar nem para medir.
  Qualquer "acurácia de tipo de falha" sobre o FD004 sem rótulo externo é
  inventada.
- **Agrupamento não-supervisionado é viável e honesto.** Agrupa-se a assinatura
  de degradação e testa-se se dois grupos estáveis emergem.

A afirmação defensável é *"recuperamos 2 grupos consistentes com os 2 modos
documentados"* — nunca *"classificamos o modo de falha com X% de acurácia"*.
Essa distinção é o ponto principal desta seção.

### A assinatura

Para cada unidade de treino:

```
assinatura = média(z nos últimos 20 ciclos) − média(z na região saudável)
assinatura = assinatura / ‖assinatura‖
```

Duas decisões carregam o resultado:

- **Subtrair a linha de base da própria unidade** remove o efeito residual de
  regime e a variação entre motores. O que sobra é a *mudança*, não o nível.
- **Normalizar para norma 1** separa **modo** de **severidade**. Sem isso, o
  k-means agruparia "degradou muito" contra "degradou pouco" — que não é a
  pergunta.

### Validação sem rótulo

Sem verdade de referência, "os grupos existem" precisa ser **demonstrado**: o
k-means devolve k grupos mesmo quando os dados são uma nuvem única. Três
verificações independentes:

1. **Silhueta por k** — se k=2 ficasse muito atrás dos demais, a hipótese dos
   dois modos não estaria nesta assinatura.
2. **Estabilidade** — reagrupar em subamostras de 80% das unidades e comparar
   com a partição de referência via ARI. Partição instável é artefato.
3. **Nulo paramétrico** — gerar dados de uma **única** gaussiana com a mesma
   média e covariância das assinaturas reais, reprojetados na esfera unitária, e
   agrupar do mesmo jeito. Se a silhueta real não superar o percentil 95 dessa
   distribuição, k=2 não diz nada. É a ideia da estatística de *gap*, com um
   nulo que preserva a correlação entre sensores.

Mais um **contra-teste de confusão**: se os grupos coincidirem com a exposição a
regime operacional, não são modos de falha — são regime disfarçado. A comparação
é feita sobre a fração de ciclos de cada unidade em cada regime, e não sobre o
"regime dominante": no FD004 toda unidade passa pelos 6 regimes, então regime
dominante seria praticamente o mesmo rótulo para a frota inteira, e o
contra-teste nunca acusaria nada.

O veredito no relatório é **gerado**, não escrito. Se a silhueta cair abaixo do
nulo ou a partição ficar instável, o arquivo diz isso — em vez de repetir uma
conclusão favorável escrita à mão em outro dia.

**→ [ml-results/fault-mode-clustering.md](ml-results/fault-mode-clustering.md)**

---

## Como rodar

```bash
pip install -e ".[ml]"

make detect-anomalies       # ou: python -m engineering.ml.anomaly
make cluster-fault-modes    # ou: python -m engineering.ml.fault_modes

python -m engineering.ml.anomaly --detector mahalanobis   # só um
python -m engineering.ml.anomaly --no-report              # sem regravar docs/
```

Ou pelo Airflow: DAG `health_analytics` (requer `run_dbt` já executado).

## Limitações

- **O rótulo de anomalia deriva do RUL**, não é independente. Mede se o detector
  reencontra o fim de vida conhecido, com a vantagem real de fazê-lo sem prever
  RUL e sem histórico de falha.
- **Vazamento transdutivo residual**: as estatísticas de normalização por regime
  são calculadas sobre todas as unidades de treino, incluindo as que caem no fold
  de avaliação. O efeito é pequeno (médias e desvios sobre ~61 mil linhas de 249
  unidades) e a alternativa — recalcular a normalização por fold — moveria a
  engenharia de features do dbt para o Python, quebrando a garantia de que treino
  e inferência leem a mesma tabela. É uma troca consciente, não um descuido.
- **Os parâmetros da regra de alarme não foram otimizados.** EWMA α, quantil e
  persistência são escolhas razoáveis de partida; a curva antecedência × falso
  alarme em função deles é o próximo passo natural, e é a conversa que a operação
  precisa ter antes de calibrar.
- **Os grupos de modo de falha não têm nome.** Sabemos que são dois e quais
  sensores os separam; dizer *qual* é HPC e *qual* é Fan exigiria conhecimento do
  modelo termodinâmico da turbina, não dos dados.
- **A assinatura só existe para unidades que falharam.** As unidades de teste são
  truncadas, então o agrupamento roda apenas sobre o split `train`. Atribuir modo
  a uma unidade em operação exigiria uma assinatura parcial — viável, mas é outro
  problema.
- **Nenhum modelo sequencial** foi tentado na detecção. Um autoencoder LSTM sobre
  as janelas de 30 ciclos é o candidato natural, e a infraestrutura de janelas
  ([sequences.py](../engineering/ml/sequences.py)) já existe.
