"""Gera o JSON Schema de cada ferramenta a partir da assinatura e do docstring.

O SDK da Anthropic tem um decorador (`@beta_tool`) que faz isso sozinho. Aqui
nao ha decorador: as ferramentas sao funcoes Python comuns, e este modulo le a
assinatura (`inspect.signature`) e o docstring para montar o bloco `tools` do
formato OpenAI, que e o que Ollama e Groq aceitam.

Isso e mais do que uma conveniencia -- e o que mantem `tools.py` agnostico de
provedor. Trocar Ollama por Groq, ou voltar para a Anthropic, mexe aqui e em
`providers.py`; as ferramentas e a verificacao de aterramento nao sabem que
provedor existe.

**A descricao importa mais com modelo pequeno.** Um modelo de 14B escolhe
ferramenta pelo texto da descricao com muito menos margem que um modelo de
fronteira: se a descricao de `resumo_da_frota` nao disser que ela agrega, ele
tenta somar os resultados de `fila_de_manutencao` na cabeca. Por isso o
docstring inteiro vira descricao, nao so a primeira linha -- inclusive o
paragrafo de `resumo_da_frota` que explica que as razoes sao recalculadas.
"""

from __future__ import annotations

import inspect
import re
import types
import typing
from collections.abc import Callable, Sequence
from typing import Any

# "    nome: descricao" dentro da secao Args do docstring (estilo Google).
_ARG = re.compile(r"^\s{4}(\w+):\s*(.+)$")

_TIPOS_JSON: dict[Any, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
}


def _sem_optional(anotacao: Any) -> Any:
    """Descasca `X | None` / `Optional[X]`, devolvendo X."""
    if typing.get_origin(anotacao) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(anotacao) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return anotacao


def _tipo_json(anotacao: Any) -> str:
    if anotacao is inspect.Parameter.empty:
        return "string"
    if isinstance(anotacao, str):
        # `from __future__ import annotations` deixa a anotacao como texto se a
        # avaliacao falhou. Cair para o nome escrito e melhor que assumir string.
        nome = anotacao.replace("| None", "").replace("Optional", "").strip(" []")
        return {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}.get(nome, "string")
    return _TIPOS_JSON.get(_sem_optional(anotacao), "string")


def _tipo_de(parametro: inspect.Parameter) -> str | list[str]:
    """O tipo do parametro no schema, aceitando null quando ele e opcional.

    Um filtro opcional PRECISA aceitar null, porque o modelo manda null nele:

        {"criticality": null, "plant_code": null, "tier": null}

    A Groq valida a tool call contra o schema ANTES de executar, e devolvia 400
    ("expected string, but got null") em toda pergunta sobre a frota inteira. O
    Ollama nao valida, entao aceitava o mesmo null e seguia -- o bug so existia
    em um dos provedores, e so apareceu ao rodar a avaliacao contra os dois.

    Antes daqui saia so `"string"`, por medo de que `["string", "null"]` fizesse
    modelo pequeno mandar a STRING "null". Era um risco real, mas hipotetico; o
    400 e observado. E os dois nao sao simetricos: a string "null" chega como
    filtro que nao casa nada, enquanto o 400 derruba a resposta inteira.

    Parametro com default concreto (`limite: int = 10`) NAO ganha null: omitir
    ja significa "use o padrao", e aceitar null ali so criaria um segundo jeito
    de dizer a mesma coisa.
    """
    tipo = _tipo_json(parametro.annotation)
    return [tipo, "null"] if parametro.default is None else tipo


def _assinatura(funcao: Callable) -> inspect.Signature:
    """Assinatura com as anotacoes resolvidas.

    `tools.py` usa `from __future__ import annotations`, entao sem `eval_str` as
    anotacoes chegam como string e TODO parametro viraria `"string"` no schema
    -- inclusive `limite: int`, que o modelo passaria entre aspas.
    """
    try:
        return inspect.signature(funcao, eval_str=True)
    except (NameError, TypeError):
        return inspect.signature(funcao)


def descricao_e_args(funcao: Callable) -> tuple[str, dict[str, str]]:
    """Separa o docstring em (descricao, {parametro: descricao}).

    A descricao e tudo que vem ANTES de `Args:` -- resumo e paragrafos de
    contexto. Isso e deliberado: o texto que explica por que a ferramenta existe
    e o que mais ajuda o modelo a escolher a certa.
    """
    doc = inspect.getdoc(funcao) or ""
    corpo, _, secao_args = doc.partition("\nArgs:\n")

    args: dict[str, str] = {}
    ultimo: str | None = None
    for linha in secao_args.splitlines():
        if not linha.strip():
            continue
        casou = _ARG.match(linha)
        if casou:
            ultimo, args[casou.group(1)] = casou.group(1), casou.group(2).strip()
        elif ultimo:
            # Continuacao indentada da descricao do parametro anterior.
            args[ultimo] += " " + linha.strip()

    return corpo.strip(), args


def para_openai(funcao: Callable) -> dict[str, Any]:
    """Monta o bloco `tools[i]` do formato OpenAI para uma ferramenta."""
    descricao, docs_de_arg = descricao_e_args(funcao)

    propriedades: dict[str, Any] = {}
    obrigatorios: list[str] = []

    for nome, parametro in _assinatura(funcao).parameters.items():
        propriedade: dict[str, Any] = {"type": _tipo_de(parametro)}
        if nome in docs_de_arg:
            propriedade["description"] = docs_de_arg[nome]

        if parametro.default is inspect.Parameter.empty:
            obrigatorios.append(nome)
        elif parametro.default is not None:
            # O default entra na descricao, nao como `default` do schema: modelo
            # pequeno ignora a chave `default` com frequencia, mas le a frase.
            propriedade["description"] = f"{propriedade.get('description', '')} Padrao: {parametro.default}.".strip()

        propriedades[nome] = propriedade

    return {
        "type": "function",
        "function": {
            "name": funcao.__name__,
            "description": descricao,
            "parameters": {
                "type": "object",
                "properties": propriedades,
                "required": obrigatorios,
                # Sem isto, modelo pequeno inventa argumento ("plant" em vez de
                # "plant_code") e o erro so aparece como filtro que nao filtrou.
                "additionalProperties": False,
            },
        },
    }


def catalogo(funcoes: Sequence[Callable]) -> tuple[list[dict[str, Any]], dict[str, Callable]]:
    """Devolve (schemas para a API, mapa nome -> funcao) para uma lista de ferramentas."""
    return [para_openai(f) for f in funcoes], {f.__name__: f for f in funcoes}
