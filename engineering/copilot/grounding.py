"""Verifica se todo numero da resposta veio de uma chamada de ferramenta.

Esta e a garantia central do copiloto. Um modelo de linguagem escreve numero
plausivel com a mesma fluencia com que escreve numero certo, e "o RUL previsto e
de 47 ciclos" nao traz nenhuma marca de que 47 foi lido ou inventado. Instrucao
de prompt reduz a frequencia disso; nao elimina, e sobretudo nao permite
DETECTAR quando acontece.

A verificacao e mecanica: extrai os numeros do texto final, extrai os numeros de
todos os resultados de ferramenta daquela conversa, e reporta os que nao tem
origem. Roda depois de cada resposta, sem depender do modelo cooperar.

## O que conta como "vem de"

Numero raramente aparece no texto igual ao do JSON: o modelo arredonda (17.30 ->
17,3), formata em pt-BR (118935420.5 -> "R$ 118,9 milhoes") e faz aritmetica
legitima de apresentacao. Tratar isso como alucinacao seria um alarme falso a
cada frase. Entao um numero e considerado aterrado quando:

- bate exatamente com algum valor de resultado; ou
- bate com algum valor arredondado para as casas decimais que o texto usou; ou
- e uma escala do valor (milhar, milhao) coerente com a unidade escrita; ou
- esta na lista de numeros dispensados (ver `_DISPENSADOS`).

Nada disso e frouxo por conveniencia: cada regra corresponde a uma
transformacao que o modelo pode fazer sem introduzir informacao nova. Somar dois
valores, calcular uma porcentagem ou tirar uma media NAO estao na lista -- sao
exatamente onde erro entra sem aviso, e devem aparecer como nao aterrados.

## O que esta verificacao NAO faz

Nao verifica se o numero certo foi usado no lugar certo. Trocar o MTBF pelo MTTR
passa, porque os dois vieram de ferramenta. Ela fecha a porta da invencao, nao a
da confusao -- e a distincao esta dita porque um leitor que assume a segunda
confia demais no resultado.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# Numeros que nao precisam de origem em ferramenta. A lista e curta de
# proposito: cada entrada e um buraco na verificacao.
_DISPENSADOS = {
    # Anos e datas ficam de fora porque nao sao afirmacao sobre a frota.
    *range(1900, 2101),
    # Ordinais e contagens de lista ("os 3 primeiros", "em 2 lugares").
    *range(0, 11),
    # Teto do RUL: constante do projeto, documentada na ADR 0006.
    125,
    # Percentuais de referencia comuns em texto ("100%", "50%").
    50,
    100,
}

# Espacos que modelo usa como separador de milhar: comum, nao-separavel (NBSP) e
# nao-separavel estreito, que e o separador tipografico correto para isso.
_ESPACOS_DE_MILHAR = "   "

# O menos so conta como SINAL quando nao vem colado em identificador. Sem a
# guarda, "EQ-TST-0173" era lido como -173, e a verificacao se contradizia: o
# resultado da ferramenta traz o id com hifen comum (-173), enquanto um modelo
# que escreve com hifen nao-separavel (U+2011, que `-?` nao casa) produz +173.
# Mesmo ativo, sinais opostos, alarme falso. Com o Ollama passava por acidente,
# porque ele usa hifen comum nos dois lados.
_SINAL = r"(?:(?<![^\W\d_])-)?"

# Casa numero em pt-BR, en-US e com espaco de milhar:
#   1.234,56 | 1,234.56 | 609 959,33 | 1234.56 | 47
#
# A forma com espaco EXIGE parte decimal. Sem essa exigencia, "os 3 primeiros
# 100 ativos" viraria 3100 -- juntar numeros que a prosa separou criaria
# exatamente o falso positivo que a regra existe para evitar.
#
# O `+` no grupo de milhar (nao `*`) e o que faz "2024" ser lido inteiro. Com
# `*`, a primeira alternativa casava "202" -- tres digitos, zero grupos de
# milhar -- e sobrava um "4" solto, que virava um numero fantasma sem origem.
_NUMERO = re.compile(
    rf"{_SINAL}\d{{1,3}}(?:[{_ESPACOS_DE_MILHAR}]\d{{3}})+[.,]\d+"
    rf"|{_SINAL}\d{{1,3}}(?:[.,]\d{{3}})+(?:[.,]\d+)?"
    rf"|{_SINAL}\d+(?:[.,]\d+)?"
)

# Sufixos de escala que o modelo usa ao resumir valores grandes.
_ESCALAS = {
    "mil": 1_000,
    "k": 1_000,
    "milhao": 1_000_000,
    "milhoes": 1_000_000,
    "milhão": 1_000_000,
    "milhões": 1_000_000,
    "mi": 1_000_000,
    "m": 1_000_000,
    "bilhao": 1_000_000_000,
    "bilhoes": 1_000_000_000,
}


@dataclass(frozen=True)
class NumeroSuspeito:
    """Um numero do texto sem origem identificavel nos resultados."""

    texto: str
    valor: float
    contexto: str


@dataclass
class Veredito:
    """Resultado da verificacao de aterramento."""

    aterrado: bool
    numeros_no_texto: int
    numeros_verificados: int
    suspeitos: list[NumeroSuspeito] = field(default_factory=list)

    @property
    def resumo(self) -> str:
        if self.numeros_no_texto == 0:
            return "Resposta sem numeros: nada a verificar."
        if self.aterrado:
            return (
                f"{self.numeros_verificados} de {self.numeros_no_texto} numeros "
                "conferidos nos resultados das ferramentas."
            )
        return f"{len(self.suspeitos)} de {self.numeros_no_texto} numeros SEM origem nos resultados: " + ", ".join(
            s.texto for s in self.suspeitos
        )


def _sem_espaco_de_milhar(texto: str) -> str:
    for espaco in _ESPACOS_DE_MILHAR:
        texto = texto.replace(espaco, "")
    return texto


def _para_float(texto: str) -> float | None:
    """Converte um numero escrito em pt-BR ou en-US para float."""
    t = _sem_espaco_de_milhar(texto.strip())
    tem_virgula, tem_ponto = "," in t, "." in t
    if tem_virgula and tem_ponto:
        # O separador decimal e o que aparece por ultimo.
        decimal = "," if t.rfind(",") > t.rfind(".") else "."
        milhar = "." if decimal == "," else ","
        t = t.replace(milhar, "").replace(decimal, ".")
    elif tem_virgula:
        # Virgula sozinha: decimal (3,5) ou milhar (1,234)? Grupos de exatamente
        # 3 digitos apos cada virgula indicam milhar.
        t = t.replace(",", "") if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+", t) else t.replace(",", ".")
    elif tem_ponto and re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def extrair_numeros_do_texto(texto: str) -> list[tuple[str, float, str]]:
    """Numeros do texto, com o trecho ao redor para o relatorio."""
    achados = []
    for m in _NUMERO.finditer(texto):
        valor = _para_float(m.group())
        if valor is None:
            continue
        inicio, fim = max(0, m.start() - 40), min(len(texto), m.end() + 40)
        achados.append((m.group(), valor, texto[inicio:fim].replace("\n", " ").strip()))
    return achados


def extrair_numeros_de(valor: Any) -> set[float]:
    """Todos os numeros de uma estrutura aninhada de resultado de ferramenta."""
    encontrados: set[float] = set()

    def _andar(v: Any) -> None:
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            encontrados.add(float(v))
        elif isinstance(v, str):
            # String pode carregar numero ("2026-03"), e resultado de ferramenta
            # e fonte confiavel, entao conta.
            for m in _NUMERO.finditer(v):
                f = _para_float(m.group())
                if f is not None:
                    encontrados.add(f)
        elif isinstance(v, dict):
            for chave, item in v.items():
                _andar(chave)
                _andar(item)
        elif isinstance(v, (list, tuple, set)):
            for item in v:
                _andar(item)

    _andar(valor)
    return encontrados


def _casas_decimais(texto: str) -> int:
    """Quantas casas decimais o texto usou -- zero se o separador for de milhar.

    Espelha `_para_float` de proposito: as duas tem que concordar sobre qual
    separador e decimal, ou a verificacao se contradiz. Foi o que aconteceu em
    "R$ 368.001" (mediana 368000,705): `_para_float` leu milhar e devolveu
    368001, `_casas_decimais` leu tres decimais, e o arredondamento correto do
    modelo virou falso alarme de numero inventado.
    """
    t = _sem_espaco_de_milhar(texto.strip())
    tem_virgula, tem_ponto = "," in t, "." in t

    if tem_virgula and tem_ponto:
        decimal = "," if t.rfind(",") > t.rfind(".") else "."
    elif tem_virgula or tem_ponto:
        decimal = "," if tem_virgula else "."
        # Grupos de exatamente 3 digitos apos cada separador: milhar, nao decimal.
        if re.fullmatch(rf"-?\d{{1,3}}(?:\{decimal}\d{{3}})+", t):
            return 0
    else:
        return 0

    parte = t.rsplit(decimal, 1)[1]
    return len(parte) if parte.isdigit() and len(parte) <= 6 else 0


def _escala_no_contexto(contexto: str) -> list[int]:
    """Multiplicadores plausiveis pelo texto ao redor do numero."""
    baixo = contexto.lower()
    escalas = [1]
    for sufixo, fator in _ESCALAS.items():
        if re.search(rf"\b{re.escape(sufixo)}\b", baixo):
            escalas.append(fator)
    return escalas


def _tem_origem(valor: float, texto: str, contexto: str, disponiveis: set[float]) -> bool:
    """Aterrado: dispensado, ou equivalente a algum valor dos resultados."""
    return valor in _DISPENSADOS or corresponde(valor, texto, contexto, disponiveis)


def corresponde(valor: float, texto: str, contexto: str, esperados: set[float]) -> bool:
    """O numero escrito equivale a algum dos esperados, aceitando apresentacao.

    Mesma regra que a verificacao de aterramento usa para decidir se um numero
    "vem de" um resultado: igualdade, arredondamento para as casas escritas,
    truncamento, ou escala coerente com a unidade no contexto.

    E publica porque a avaliacao (`evaluation.py`) precisa da MESMA nocao de
    equivalencia. Se ela tivesse a propria, "o modelo escreveu o valor certo"
    passaria a depender de qual das duas comparacoes rodou.
    """
    casas = _casas_decimais(texto)
    for escala in _escala_no_contexto(contexto):
        alvo = valor * escala
        if alvo in esperados:
            return True
        # Arredondamento: o numero escrito bate com algum valor arredondado
        # para as mesmas casas decimais.
        if any(round(d / escala, casas) == round(valor, casas) for d in esperados):
            return True
        # Truncamento: o modelo CORTOU as casas em vez de arredondar. Visto com
        # o gpt-oss-120b, que escreveu "368 000,70" para 368000,705 -- onde o
        # arredondamento correto seria ,71. E transformacao de apresentacao pela
        # mesma razao que o arredondamento: nao introduz informacao nova.
        fator = 10**casas
        if any(int(d / escala * fator) / fator == round(valor, casas) for d in esperados):
            return True
        # Porcentagem escrita como fracao do valor, e vice-versa.
        if any(abs(d - alvo) < 10 ** -(casas + 1) for d in esperados):
            return True
    return False


# Token com letra E digito: identificador ou codigo, nunca medida.
# "EQ-TRN-0048", "BR02", "XX99", "P1".
_IDENTIFICADOR = re.compile(r"\b(?=[\w‑-]*[A-Za-z])(?=[\w‑-]*\d)[\w‑-]+\b")


def numeros_de_identificadores(texto: str) -> set[float]:
    """Numeros que so aparecem dentro de codigos, nunca soltos.

    Serve para dispensar o que o usuario escreveu na PERGUNTA: perguntar "como
    esta a planta XX99?" fazia o `99` da resposta ser reportado como numero sem
    origem, nos dois modelos avaliados. Repetir um codigo que o usuario digitou
    nao e inventar medida.

    So os de dentro de identificador, e nao todos os numeros da pergunta, de
    proposito: "o MTBF e 500 dias?" nao pode transformar 500 em valor aterrado
    -- ai o usuario passaria a ser fonte de verdade sobre a frota.
    """
    return {n for token in _IDENTIFICADOR.findall(texto) for n in extrair_numeros_de(token)}


def verificar(texto: str, resultados: list[Any], pergunta: str = "") -> Veredito:
    """Confere se cada numero do texto aparece nos resultados das ferramentas.

    Args:
        texto: A resposta final do modelo.
        resultados: Os resultados de ferramenta daquela conversa, na forma como
            foram devolvidos (dicts) ou como JSON serializado.
        pergunta: A pergunta do usuario. So os numeros dentro de IDENTIFICADORES
            dela contam como origem -- ver `numeros_de_identificadores`.
    """
    disponiveis: set[float] = numeros_de_identificadores(pergunta)
    for r in resultados:
        if isinstance(r, str):
            try:
                r = json.loads(r)
            except (json.JSONDecodeError, TypeError):
                pass
        disponiveis |= extrair_numeros_de(r)

    numeros = extrair_numeros_do_texto(texto)
    suspeitos = [
        NumeroSuspeito(texto=t, valor=v, contexto=ctx)
        for t, v, ctx in numeros
        if not _tem_origem(v, t, ctx, disponiveis)
    ]

    return Veredito(
        aterrado=not suspeitos,
        numeros_no_texto=len(numeros),
        numeros_verificados=len(numeros) - len(suspeitos),
        suspeitos=suspeitos,
    )
