"""Valida o relatorio PBIR contra os JSON Schemas oficiais da Microsoft.

Contraparte do validate-model.ps1, que cobre o modelo semantico (TMDL). Aqui o
alvo e ReliabilityPM.Report: cada arquivo declara o proprio `$schema`, e este
script busca esse schema, resolve as referencias entre schemas e valida.

Os schemas sao baixados de developer.microsoft.com na primeira execucao e
ficam em cache no TEMP. Nada disso e commitado.

O que este script NAO cobre: se um `visualType` existe, se um papel de dados
("Values", "Category", "Y") e o certo para aquele tipo de visual, e se o campo
referenciado existe no modelo. O schema descreve a GRAMATICA do PBIR, nao o
vocabulario de cada visual. Ver "Validacao" no README.md.

Uso:
    python powerbi/validate-report.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

try:
    from jsonschema import Draft7Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT7
except ImportError:
    sys.exit("Faltam dependencias: pip install jsonschema referencing")

RELATORIO = Path(__file__).parent / "ReliabilityPM.Report"
CACHE = Path(os.environ.get("TEMP", "/tmp")) / "pbir-schemas"


def buscar(uri: str) -> dict:
    """Baixa um schema, com cache em disco -- o resolvedor chama isto por $ref."""
    CACHE.mkdir(parents=True, exist_ok=True)
    destino = CACHE / (uri.replace("://", "_").replace("/", "_"))
    if not destino.exists():
        with urllib.request.urlopen(uri, timeout=60) as resp:
            destino.write_bytes(resp.read())
    return json.loads(destino.read_text(encoding="utf-8"))


def recuperar(uri: str) -> Resource:
    return Resource.from_contents(buscar(uri), default_specification=DRAFT7)


def main() -> int:
    registro = Registry(retrieve=recuperar)
    arquivos = sorted(RELATORIO.rglob("*.json"))
    if not arquivos:
        print(f"Nenhum JSON em {RELATORIO}")
        return 1

    falhas = 0
    for arquivo in arquivos:
        # .pbi/ e estado local do Desktop (inclui binding de credencial); nao
        # faz parte da definicao versionada e ja esta no .gitignore.
        if ".pbi" in arquivo.parts:
            continue
        rel = arquivo.relative_to(RELATORIO.parent)
        try:
            doc = json.loads(arquivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"JSON INVALIDO | {rel}: {exc}")
            falhas += 1
            continue

        uri = doc.get("$schema")
        if not uri:
            print(f"SEM SCHEMA   | {rel}")
            continue

        validador = Draft7Validator(buscar(uri), registry=registro)
        erros = sorted(validador.iter_errors(doc), key=lambda e: list(e.path))
        if erros:
            falhas += 1
            print(f"FALHOU       | {rel}")
            for erro in erros[:5]:
                caminho = "/".join(str(p) for p in erro.path) or "(raiz)"
                print(f"               {caminho}: {erro.message[:200]}")
        else:
            print(f"ok           | {rel}")

    print()
    if falhas:
        print(f"{falhas} arquivo(s) invalido(s) de {len(arquivos)}")
        return 1
    print(f"OK: {len(arquivos)} arquivos validos contra os schemas oficiais do PBIR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
