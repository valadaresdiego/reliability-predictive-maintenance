"""Roda a avaliacao do copiloto e imprime o placar.

    python -m engineering.copilot.evaluate                # provedor detectado
    python -m engineering.copilot.evaluate --provedor groq
    python -m engineering.copilot.evaluate --ambos        # compara os dois

Nao entra na suite de testes: precisa de rede (ou de um modelo local) e leva
minutos. A logica de apuracao, essa sim, e coberta sem rede em
`tests/test_copilot_evaluation.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from engineering.copilot import providers
from engineering.copilot.evaluation import METRICAS, Atribuicao, Placar, Resultado, faixa, rodar
from engineering.copilot.perguntas import PERGUNTAS

SIMBOLO = {Atribuicao.CERTO: "ok", Atribuicao.TROCADO: "TROCADO", Atribuicao.AUSENTE: "ausente"}


def _linha(r: Resultado) -> str:
    if r.erro:
        return f"  {r.pergunta_id:22} ERRO: {r.erro}"
    marcas = [
        "ferramenta ok" if r.ferramentas_ok else "FERRAMENTA ERRADA",
        "aterrado" if r.aterrado else f"{r.numeros_sem_origem} SEM ORIGEM",
    ]
    if r.atribuicoes:
        marcas.append(", ".join(f"{k}={SIMBOLO[v]}" for k, v in r.atribuicoes.items()))
    return f"  {r.pergunta_id:22} {r.segundos:5.1f}s  " + " | ".join(marcas)


def _faixa(placares: list[Placar]) -> str:
    """Consolidado de varias repeticoes do mesmo provedor.

    Reporta a FAIXA, e nao a media: uma rodada de 20 perguntas nao e um numero,
    e apresenta-la como se fosse e o mesmo erro que a avaliacao denuncia no
    modelo -- afirmar com confianca o que a evidencia nao sustenta.
    """
    campos = dict(METRICAS)
    linhas = [f"\n=== {placares[0].modelo} ({placares[0].provedor}) -- {len(placares)} repeticoes ==="]
    for rotulo, (minimo, maximo) in faixa(placares).items():
        por_rodada = " ".join(f"{getattr(x, campos[rotulo]):.1f}" for x in placares)
        linhas.append(f"  {rotulo:22} {minimo:5.1f} a {maximo:5.1f}   (por rodada: {por_rodada})")
    return "\n".join(linhas)


def _placar(p: Placar) -> str:
    return "\n".join(
        [
            f"\n=== {p.modelo} ({p.provedor}) ===",
            f"  perguntas respondidas   {len(p.respondidas)}/{len(p.resultados)}"
            + (f"  ({p.falhas} falharam)" if p.falhas else ""),
            f"  ferramenta certa        {p.pct_ferramenta_certa:5.1f}%",
            f"  respostas aterradas     {p.pct_aterrado:5.1f}%",
            f"  atribuicao certa        {p.pct_atribuicao_certa:5.1f}%  ({p.fatos_totais} fatos esperados)",
            f"  atribuicao TROCADA      {p.pct_atribuicao_trocada:5.1f}%  <- invisivel para o aterramento",
            f"  segundos por pergunta   {p.segundos_medios:5.1f}",
        ]
    )


def _como_json(placares: list[Placar]) -> dict:
    # Sufixo por repeticao: varias rodadas do mesmo modelo colidiriam na chave, e
    # o JSON existe justamente para auditar a variacao entre elas.
    vistos: dict[str, int] = {}

    def _chave(modelo: str) -> str:
        vistos[modelo] = vistos.get(modelo, 0) + 1
        return modelo if vistos[modelo] == 1 else f"{modelo}#{vistos[modelo]}"

    return {
        _chave(p.modelo): {
            "provedor": p.provedor,
            "respondidas": len(p.respondidas),
            "falhas": p.falhas,
            "pct_ferramenta_certa": round(p.pct_ferramenta_certa, 1),
            "pct_aterrado": round(p.pct_aterrado, 1),
            "pct_atribuicao_certa": round(p.pct_atribuicao_certa, 1),
            "pct_atribuicao_trocada": round(p.pct_atribuicao_trocada, 1),
            "segundos_medios": round(p.segundos_medios, 1),
            "por_pergunta": [
                {
                    "id": r.pergunta_id,
                    "erro": r.erro,
                    "ferramentas": r.ferramentas_chamadas,
                    "ferramentas_ok": r.ferramentas_ok,
                    "aterrado": r.aterrado,
                    "numeros_sem_origem": r.numeros_sem_origem,
                    "atribuicoes": {k: v.value for k, v in r.atribuicoes.items()},
                    "texto": r.texto,
                    "segundos": round(r.segundos, 1),
                }
                for r in p.resultados
            ],
        }
        for p in placares
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Avalia o copiloto contra respostas esperadas.")
    parser.add_argument("--provedor", choices=["ollama", "groq"], help="Forca um provedor.")
    parser.add_argument("--ambos", action="store_true", help="Roda nos dois provedores disponiveis.")
    parser.add_argument("--saida", type=Path, help="Grava o resultado detalhado em JSON.")
    parser.add_argument(
        "--repeticoes",
        type=int,
        default=1,
        help="Roda o conjunto N vezes por provedor e reporta a FAIXA. A Groq nao e "
        "determinista mesmo com temperatura 0, entao uma rodada so nao diz o quanto o "
        "numero varia.",
    )
    args = parser.parse_args(argv)

    if args.ambos:
        alvos = providers.disponiveis()
    elif args.provedor:
        alvos = [p for p in providers.disponiveis() if p.nome == args.provedor]
    else:
        alvos = [providers.detectar()]

    if not alvos:
        print("Nenhum provedor disponivel.", file=sys.stderr)
        return 1

    voltas = max(1, args.repeticoes)
    placares = []
    for provedor in alvos:
        do_provedor = []
        for volta in range(voltas):
            sufixo = f" (rodada {volta + 1}/{voltas})" if voltas > 1 else ""
            print(f"\nRodando {len(PERGUNTAS)} perguntas contra {provedor.descricao()}{sufixo}...", flush=True)
            placar = rodar(PERGUNTAS, provedor, ao_terminar=lambda r: print(_linha(r), flush=True))
            do_provedor.append(placar)
            print(_placar(placar), flush=True)
        if len(do_provedor) > 1:
            print(_faixa(do_provedor), flush=True)
        placares += do_provedor

    if args.saida:
        args.saida.write_text(json.dumps(_como_json(placares), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nDetalhe gravado em {args.saida}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
