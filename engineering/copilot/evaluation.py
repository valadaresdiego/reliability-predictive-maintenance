"""Mede o copiloto contra respostas esperadas, em vez de impressao.

"O copiloto responde bem" era a maior limitacao declarada da Fase 5: sem
conjunto de perguntas com resposta conhecida, a unica evidencia eram quatro
execucoes lidas a olho. Este modulo troca isso por tres numeros.

## As tres metricas, e por que sao tres

**1. Ferramenta certa.** O modelo chamou o que a pergunta pedia? Se ele responde
"a planta BR02" com `fila_de_manutencao` em vez de `resumo_da_frota`, o numero
ate pode sair plausivel -- e vai estar errado, porque a fila mostra os piores e
o resumo agrega tudo.

**2. Aterramento.** Todo numero do texto tem origem em resultado de ferramenta?
E a metrica que ja existia (`grounding.verificar`), agora agregada.

**3. Atribuicao.** O numero certo esta junto do ROTULO certo? Esta e a metrica
nova, e existe por causa de um buraco que a Fase 5 documentou desde o inicio:
a verificacao de aterramento fecha a porta da invencao, NAO a da confusao.
Trocar MTBF por MTTR passa nela, porque os dois vieram de ferramenta.

A terceira e a razao de a avaliacao valer o esforco. As outras duas confirmam o
que ja se sabia medir; so ela mede o que estava cego.

## Como a atribuicao e verificada

Procura o rotulo no texto ("MTBF", "tempo medio entre falhas") e le o numero
mais proximo dele, dentro de uma janela curta. Isso pega o caso real: o modelo
escreve "MTBF: 35,4 horas" quando 35,4 e o MTTR.

Nao e infalivel -- prosa muito indireta ("o primeiro indicador citado acima")
escapa --, e por isso a atribuicao distingue tres estados em vez de dois:
`CERTO`, `TROCADO` (achou o rotulo, o numero ao lado esta errado) e
`AUSENTE` (nao achou o rotulo). Somar AUSENTE com TROCADO esconderia a
diferenca entre "o modelo errou" e "eu nao consegui verificar".

## De onde vem a resposta esperada

Das proprias ferramentas, calculadas no momento da avaliacao. Isso e deliberado
e nao e circular: as ferramentas SAO a fonte da verdade por desenho -- que elas
calculem certo e o que `tests/test_copilot_tools.py` verifica. Aqui a pergunta e
outra: **o modelo usa corretamente o que a ferramenta devolveu?**

Fixar os numeros em um arquivo os deixaria obsoletos no proximo `dbt build`, e
uma avaliacao que exige atualizacao manual para a cada carga de dados nao e
rodada -- vira decoracao, como o pgvector que nao construimos.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from engineering.copilot import agent, grounding, providers

# Quantos caracteres ao redor do rotulo ainda contam como "o numero dele".
#
# As duas janelas sao assimetricas porque o portugues coloca as coisas em lugares
# diferentes: a UNIDADE vem depois ("MTBF: 258,7 dias"), mas a CONTAGEM vem
# antes ("62 ativos em operacao"). A primeira versao disto so olhava para a
# frente, e marcou TROCADO todo fato de contagem dos dois modelos -- 56% e 35%
# de "erro" que era defeito da medida, nao das respostas.
#
# 90 a frente cobre "no mes mais recente (outubro 2024) foi 100 %", onde o valor
# fica a 66 caracteres do rotulo. 40 atras cobre "55,78 % corresponde a custos
# corretivos". Janelas largas so sao seguras porque identificadores e datas sao
# mascarados antes da busca -- sem isso, mais janela e mais numero espurio.
JANELA_DEPOIS = 90
JANELA_ANTES = 40

# Token com letra E digito: identificador ou codigo, nunca medida.
# "EQ-TRN-0048", "BR02", "P1". Os digitos deles precisam sumir da janela antes
# da busca -- "EQ-TST-0173" fica a 10 caracteres do rotulo "RUL" e vencia o
# 4,61 que estava a 48, marcando TROCADO uma resposta correta.
_IDENTIFICADOR = re.compile(r"\b(?=[\w‑-]*[A-Za-z])(?=[\w‑-]*\d)[\w‑-]+\b")

# Ano de quatro digitos. Data nao e medida, pela mesma razao que identificador
# nao e -- e "(outubro 2024) foi 100 %" tinha o 2024 vencendo o 100 por
# proximidade, marcando TROCADA uma resposta correta do gpt-oss-120b.
_ANO = re.compile(r"\b(?:19|20)\d{2}\b")


class Atribuicao(StrEnum):
    CERTO = "certo"
    TROCADO = "trocado"
    AUSENTE = "ausente"


@dataclass(frozen=True)
class Fato:
    """Um numero que a resposta deveria conter, e como reconhece-lo no texto.

    `rotulos` sao as formas pelas quais o modelo pode nomear o valor. Varias
    porque ele alterna entre a sigla e o nome por extenso, e exigir uma so
    mediria vocabulario em vez de correcao.
    """

    chave: str
    valor: float
    rotulos: tuple[str, ...]


@dataclass(frozen=True)
class Pergunta:
    """Uma pergunta com o que se espera dela.

    `fatos` e uma funcao, nao uma lista: os valores sao lidos dos marts no
    momento da avaliacao (ver o docstring do modulo).
    """

    id: str
    texto: str
    ferramentas_esperadas: frozenset[str]
    fatos: Callable[[], list[Fato]]


@dataclass
class Resultado:
    """O que se apurou de uma resposta."""

    pergunta_id: str
    # A resposta inteira. Guardada porque foi lendo o texto que se descobriu que
    # a metrica de atribuicao estava errada, nao os modelos -- avaliacao que nao
    # se pode auditar e dificil de confiar.
    texto: str = ""
    ferramentas_chamadas: list[str] = field(default_factory=list)
    ferramentas_ok: bool = False
    aterrado: bool = False
    numeros_no_texto: int = 0
    numeros_sem_origem: int = 0
    atribuicoes: dict[str, Atribuicao] = field(default_factory=dict)
    segundos: float = 0.0
    erro: str | None = None

    @property
    def fatos_certos(self) -> int:
        return sum(1 for a in self.atribuicoes.values() if a is Atribuicao.CERTO)

    @property
    def fatos_trocados(self) -> int:
        return sum(1 for a in self.atribuicoes.values() if a is Atribuicao.TROCADO)


def _sem_acento(texto: str) -> str:
    """Normaliza para comparar rotulo: o modelo escreve "media" e "média"."""
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


@dataclass(frozen=True)
class _Candidato:
    """Um numero perto do rotulo, com a distancia ate ele."""

    distancia: int
    escrito: str
    valor: float
    janela: str


def _apagar(padrao: re.Pattern, janela: str) -> str:
    """Espacos no lugar, e nao remocao: o criterio e proximidade, e encurtar a
    janela mudaria quem ganha."""
    return padrao.sub(lambda m: " " * len(m.group()), janela)


def _so_medidas(janela: str) -> str:
    """Deixa na janela so o que pode ser uma medida.

    Codigos ("EQ-TRN-0048", "XX99") e anos ("outubro 2024") sao nomes e datas,
    nao valores medidos -- e por proximidade venciam o numero certo.
    """
    return _apagar(_ANO, _apagar(_IDENTIFICADOR, janela))


def _candidato_antes(janela: str, cortada: bool) -> _Candidato | None:
    """O ultimo numero da janela anterior ao rotulo -- o mais proximo dele.

    `cortada` diz se a janela bateu no limite de tamanho ou no inicio do texto.
    So no primeiro caso um numero encostado na borda e suspeito de truncamento:
    texto que COMECA com o numero ("12 ativos em P1") nao esta cortado.
    """
    achados = grounding.extrair_numeros_do_texto(janela)
    if not achados:
        return None
    escrito, valor, _ = achados[-1]
    if cortada and janela.rfind(escrito) == 0:
        return None
    return _Candidato(len(janela) - (janela.rfind(escrito) + len(escrito)), escrito, valor, janela)


def _candidato_depois(janela: str, cortada: bool) -> _Candidato | None:
    """O primeiro numero da janela seguinte ao rotulo -- o mais proximo dele.

    Numero truncado nao e numero: foi assim que "(outubro 2024)" virou "20".
    Mas so quando a janela foi CORTADA -- se ela acabou junto com o texto, o
    numero esta inteiro.
    """
    achados = grounding.extrair_numeros_do_texto(janela)
    if not achados:
        return None
    escrito, valor, _ = achados[0]
    if cortada and janela.find(escrito) + len(escrito) == len(janela):
        return None
    return _Candidato(janela.find(escrito), escrito, valor, janela)


def valor_perto_do_rotulo(texto: str, rotulos: Sequence[str], esperado: float) -> Atribuicao:
    """O numero MAIS PROXIMO do rotulo bate com o esperado?

    Proximidade nos dois sentidos, porque o portugues usa os dois: "MTBF: 258,7"
    poe o valor depois, "62 ativos em operacao" poe a contagem antes. Empate vai
    para o de depois, que e a forma de rotulo explicito ("MTBF: ...").

    So o mais proximo conta. Aceitar qualquer numero da janela deixaria
    "MTBF 35,4 h (MTTR 258,7 d)" passar como certo quando se espera o MTBF.

    Devolve AUSENTE se o rotulo nao aparece -- que e diferente de o modelo ter
    escrito o numero errado, e por isso nao pode virar a mesma contagem.
    """
    normalizado = _sem_acento(texto)
    achou_rotulo = False
    candidatos: list[_Candidato] = []

    for rotulo in rotulos:
        alvo = _sem_acento(rotulo)
        for casamento in re.finditer(re.escape(alvo), normalizado):
            achou_rotulo = True
            # As janelas saem do texto ORIGINAL: normalizar so serve para achar
            # o rotulo; o numero precisa dos separadores como o modelo escreveu.
            inicio, fim = casamento.start() - JANELA_ANTES, casamento.end() + JANELA_DEPOIS
            antes = _so_medidas(texto[max(0, inicio) : casamento.start()])
            depois = _so_medidas(texto[casamento.end() : fim])
            # "depois" primeiro: no empate `min` devolve o primeiro da lista, e a
            # forma de rotulo explicito ("MTBF: 258,7") deve ganhar.
            candidatos += [
                c
                for c in (_candidato_depois(depois, fim < len(texto)), _candidato_antes(antes, inicio > 0))
                if c
            ]

    if not candidatos:
        return Atribuicao.TROCADO if achou_rotulo else Atribuicao.AUSENTE

    # O mais proximo entre TODAS as ocorrencias, nao o da primeira. O modelo
    # repete o rotulo -- "**MTBF (Mean Time Between Failures)**: O MTBF ... e de
    # 328.5 dias" --, e decidir na primeira ocorrencia media um cabecalho em vez
    # da frase que carrega o numero.
    perto = min(candidatos, key=lambda c: c.distancia)
    bate = grounding.corresponde(perto.valor, perto.escrito, perto.janela, {esperado})
    return Atribuicao.CERTO if bate else Atribuicao.TROCADO


def avaliar_resposta(pergunta: Pergunta, resposta: agent.Resposta, fatos: list[Fato]) -> Resultado:
    """Apura as tres metricas de uma resposta ja obtida. Sem rede."""
    chamadas = [c.ferramenta for c in resposta.chamadas if c.ok]
    veredito = resposta.veredito

    return Resultado(
        pergunta_id=pergunta.id,
        texto=resposta.texto,
        ferramentas_chamadas=chamadas,
        # Subconjunto, nao igualdade: chamar uma ferramenta a mais para conferir
        # nao e erro. Deixar de chamar a que a pergunta exige, e.
        ferramentas_ok=pergunta.ferramentas_esperadas <= set(chamadas),
        aterrado=veredito.aterrado if veredito else False,
        numeros_no_texto=veredito.numeros_no_texto if veredito else 0,
        numeros_sem_origem=len(veredito.suspeitos) if veredito else 0,
        atribuicoes={f.chave: valor_perto_do_rotulo(resposta.texto, f.rotulos, f.valor) for f in fatos},
    )


@dataclass
class Placar:
    """Agregado de uma rodada, por modelo."""

    provedor: str
    modelo: str
    resultados: list[Resultado] = field(default_factory=list)

    @property
    def respondidas(self) -> list[Resultado]:
        return [r for r in self.resultados if r.erro is None]

    def _pct(self, quantos: int) -> float:
        return 100.0 * quantos / len(self.respondidas) if self.respondidas else 0.0

    @property
    def pct_ferramenta_certa(self) -> float:
        return self._pct(sum(1 for r in self.respondidas if r.ferramentas_ok))

    @property
    def pct_aterrado(self) -> float:
        return self._pct(sum(1 for r in self.respondidas if r.aterrado))

    @property
    def fatos_totais(self) -> int:
        return sum(len(r.atribuicoes) for r in self.respondidas)

    def _pct_fatos(self, quantos: int) -> float:
        return 100.0 * quantos / self.fatos_totais if self.fatos_totais else 0.0

    @property
    def pct_atribuicao_certa(self) -> float:
        return self._pct_fatos(sum(r.fatos_certos for r in self.respondidas))

    @property
    def pct_atribuicao_trocada(self) -> float:
        """A metrica que a verificacao de aterramento nao consegue enxergar."""
        return self._pct_fatos(sum(r.fatos_trocados for r in self.respondidas))

    @property
    def segundos_medios(self) -> float:
        return sum(r.segundos for r in self.respondidas) / len(self.respondidas) if self.respondidas else 0.0

    @property
    def falhas(self) -> int:
        return sum(1 for r in self.resultados if r.erro is not None)


# As metricas do placar, na ordem em que sao reportadas. Existe para a faixa de
# repeticoes nao ter uma lista propria que possa divergir da do relatorio.
METRICAS = (
    ("ferramenta certa", "pct_ferramenta_certa"),
    ("respostas aterradas", "pct_aterrado"),
    ("atribuicao certa", "pct_atribuicao_certa"),
    ("atribuicao TROCADA", "pct_atribuicao_trocada"),
    ("segundos por pergunta", "segundos_medios"),
)


def faixa(placares: Sequence[Placar]) -> dict[str, tuple[float, float]]:
    """Minimo e maximo de cada metrica entre repeticoes.

    Existe porque UMA rodada nao e um numero, e apresenta-la como se fosse e o
    mesmo erro que a avaliacao denuncia no modelo. A Groq nao e determinista
    mesmo com temperatura 0 -- roteamento de MoE e batching variam entre
    requisicoes --, e a mesma pergunta muda de veredito entre execucoes. Faixa
    diz o que uma amostra pequena permite afirmar; media sozinha nao.
    """
    return {
        rotulo: (min(getattr(p, campo) for p in placares), max(getattr(p, campo) for p in placares))
        for rotulo, campo in METRICAS
    }


def rodar(
    perguntas: Sequence[Pergunta],
    provedor: providers.Provedor,
    cliente: Any = None,
    ao_terminar: Callable[[Resultado], None] | None = None,
) -> Placar:
    """Roda o conjunto contra um provedor. Esta e a unica parte que usa rede."""
    cliente = cliente or providers.criar_cliente(provedor)
    placar = Placar(provedor=provedor.nome, modelo=provedor.modelo)

    for pergunta in perguntas:
        inicio = time.monotonic()
        try:
            resposta = agent.responder(pergunta.texto, cliente=cliente, provedor=provedor)
            resultado = avaliar_resposta(pergunta, resposta, pergunta.fatos())
        except Exception as erro:  # noqa: BLE001 - uma pergunta que falha nao derruba a rodada
            resultado = Resultado(pergunta_id=pergunta.id, erro=f"{type(erro).__name__}: {erro}")
        resultado.segundos = time.monotonic() - inicio

        placar.resultados.append(resultado)
        if ao_terminar:
            ao_terminar(resultado)

    return placar
