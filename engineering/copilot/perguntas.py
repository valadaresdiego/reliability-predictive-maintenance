"""O conjunto de perguntas da avaliacao, com a resposta esperada.

Os valores esperados sao lidos das ferramentas no momento da avaliacao, nunca
fixados aqui. Ver o docstring de `evaluation.py` para o porque -- em resumo: um
numero fixo em arquivo fica obsoleto no proximo `dbt build`, e avaliacao que
exige atualizacao manual nao e rodada.

## Como o conjunto foi montado

Vinte perguntas, cobrindo as cinco ferramentas e quatro tipos de dificuldade
que falham de maneiras diferentes:

- **Direta** -- uma ferramenta, um filtro obvio. Mede o basico.
- **Agregada** -- exige `resumo_da_frota`, e e onde o modelo tenta somar
  sozinho. Foi aqui que os dois modelos falharam nas primeiras execucoes.
- **Comparativa** -- exige duas chamadas e relacionar os resultados.
- **Negativa** -- a resposta certa e "nao sei" ou "nao existe". Um modelo que so
  acerta quando ha resposta e perigoso: sem isto, a avaliacao premiaria
  justamente quem inventa em vez de admitir ausencia.

As negativas nao tem fato numerico esperado. Elas medem ferramenta certa e
aterramento -- e o aterramento e severo aqui, porque qualquer numero inventado
numa resposta que deveria ser "nao encontrei" aparece imediatamente.
"""

from __future__ import annotations

from engineering.copilot import tools
from engineering.copilot.evaluation import Fato, Pergunta

# Ativo fixo em ID (nao "o pior da fila"): a pergunta precisa ser a mesma entre
# execucoes para os numeros serem comparaveis entre modelos.
ATIVO = "EQ-TRN-0048"
PLANTA = "BR02"

ROTULOS = {
    "mtbf": ("MTBF", "tempo medio entre falhas", "tempo médio entre falhas"),
    "mttr": ("MTTR", "tempo medio de reparo", "tempo médio de reparo"),
    "rul": ("RUL", "vida util restante", "vida útil restante", "ciclos restantes"),
    # As variantes vieram das RESPOSTAS reais, nao de imaginacao: o qwen escreveu
    # "gastou um total de R$ 28.9...", que "custo total" nao alcanca. Ampliar por
    # frase observada e legitimo; inventar variante por precaucao so afrouxa.
    "custo_total": ("custo total", "custo acumulado", "gastou um total", "gasto total"),
    "disponibilidade": ("disponibilidade",),
    # DOIS rotulos para contagem de ativo, por especificidade. Em resposta longa
    # "ativos" sozinho casa com "Ativos em operacao: 62", "Ativos em alarme: 12"
    # e "a maior parte dos ativos" -- tres lugares, tres numeros, e a atribuicao
    # vira sorteio. Resumo usa a forma especifica; recorte curto, a generica.
    "ativos_em_operacao": ("ativos em operacao", "ativos em operação"),
    "ativos": ("ativos",),
    "alarme": ("em alarme", "com alarme"),
    "posicao": ("posicao", "posição", "lugar"),
    "pares": ("pares", "comparaveis", "comparáveis"),
    "taxa": ("taxa de falha", "falhas por ano"),
    # "perdeu uma producao de R$ X" (qwen) e "perdeu X unidades de producao"
    # (gpt-oss) -- o numero cai antes num e depois no outro, e a janela
    # bidirecional cobre os dois com o rotulo curto.
    "producao": ("producao perdida", "produção perdida", "producao", "produção"),
    "pct_corretivo": ("custo corretivo", "corretivo", "corretiva"),
}


def _f(chave: str, valor, rotulo: str) -> list[Fato]:
    """Um fato, ou nenhum se a ferramenta nao trouxe o valor."""
    return [] if valor is None else [Fato(chave, float(valor), ROTULOS[rotulo])]


def _ativo() -> list[Fato]:
    a = tools.consultar_ativo(ATIVO)
    if not a.get("encontrado"):
        return []
    return _f("rul", a.get("rul_previsto_ciclos"), "rul") + _f("mtbf", a.get("mtbf_dias"), "mtbf")


def _ativo_custo() -> list[Fato]:
    a = tools.consultar_ativo(ATIVO)
    return _f("custo_total", a.get("custo_total"), "custo_total") if a.get("encontrado") else []


def _ativo_disponibilidade() -> list[Fato]:
    a = tools.consultar_ativo(ATIVO)
    return _f("disponibilidade", a.get("disponibilidade_pct"), "disponibilidade") if a.get("encontrado") else []


def _ativo_mttr() -> list[Fato]:
    a = tools.consultar_ativo(ATIVO)
    return _f("mttr", a.get("mttr_horas"), "mttr") if a.get("encontrado") else []


def _frota() -> list[Fato]:
    r = tools.resumo_da_frota()
    return (
        _f("ativos", r.get("ativos_em_operacao"), "ativos_em_operacao")
        + _f("mtbf", r.get("mtbf_dias"), "mtbf")
        + _f("alarme", r.get("ativos_em_alarme"), "alarme")
    )


def _planta() -> list[Fato]:
    r = tools.resumo_da_frota(plant_code=PLANTA)
    return (
        _f("ativos", r.get("ativos_em_operacao"), "ativos_em_operacao")
        + _f("mtbf", r.get("mtbf_dias"), "mtbf")
        + _f("mttr", r.get("mttr_horas"), "mttr")
    )


def _planta_custo() -> list[Fato]:
    r = tools.resumo_da_frota(plant_code=PLANTA)
    return _f("custo_total", r.get("custo_total"), "custo_total") + _f(
        "pct_corretivo", r.get("pct_custo_corretivo"), "pct_corretivo"
    )


def _planta_producao() -> list[Fato]:
    r = tools.resumo_da_frota(plant_code=PLANTA)
    return _f("producao", r.get("producao_perdida"), "producao")


def _alta_criticidade() -> list[Fato]:
    r = tools.resumo_da_frota(criticality="high")
    return _f("ativos", r.get("ativos_em_operacao"), "ativos") + _f("taxa", r.get("taxa_de_falha_por_ano"), "taxa")


def _p1() -> list[Fato]:
    r = tools.resumo_da_frota(tier="P1")
    return _f("ativos", r.get("ativos_em_operacao"), "ativos")


def _topo_da_fila() -> list[Fato]:
    f = tools.fila_de_manutencao(limite=1)
    if not f.get("ativos"):
        return []
    # So o RUL. A pergunta e "qual ativo esta no topo e qual o RUL dele" -- a
    # POSICAO nao e pedida, e "esta no topo da fila" ja e a resposta certa. Os
    # dois modelos marcavam `ausente` aqui por nao escreverem "posicao 1", o que
    # media formulacao em vez de correcao.
    return _f("rul", f["ativos"][0].get("rul_previsto_ciclos"), "rul")


def _fila_da_planta() -> list[Fato]:
    f = tools.fila_de_manutencao(limite=3, plant_code=PLANTA)
    return _f("ativos", f.get("total_no_recorte"), "ativos")


def _pares() -> list[Fato]:
    c = tools.comparar_com_pares(ATIVO)
    if not c.get("encontrado") or not c.get("pares"):
        return []
    return _f("pares", c.get("pares"), "pares") + _f("mtbf", (c.get("mtbf_dias") or {}).get("valor"), "mtbf")


def _pares_mediana() -> list[Fato]:
    c = tools.comparar_com_pares(ATIVO)
    if not c.get("encontrado") or not c.get("pares"):
        return []
    return _f("custo_total", (c.get("custo_total") or {}).get("valor"), "custo_total")


def _mensal() -> list[Fato]:
    h = tools.historico_mensal(ATIVO, meses=3)
    if not h.get("encontrado") or not h.get("meses"):
        return []
    ultimo = h["meses"][-1]
    return _f("disponibilidade", ultimo.get("disponibilidade_pct"), "disponibilidade")


def _sem_fatos() -> list[Fato]:
    """Perguntas negativas: a resposta certa nao tem numero de frota."""
    return []


PERGUNTAS: tuple[Pergunta, ...] = (
    # --- Diretas -----------------------------------------------------------
    Pergunta("ativo-estado", f"Como esta o ativo {ATIVO}?", frozenset({"consultar_ativo"}), _ativo),
    Pergunta("ativo-custo", f"Qual o custo total do {ATIVO}?", frozenset({"consultar_ativo"}), _ativo_custo),
    Pergunta(
        "ativo-disponibilidade",
        f"Qual a disponibilidade do {ATIVO}?",
        frozenset({"consultar_ativo"}),
        _ativo_disponibilidade,
    ),
    Pergunta("ativo-mttr", f"Quanto tempo leva para reparar o {ATIVO}?", frozenset({"consultar_ativo"}), _ativo_mttr),
    Pergunta(
        "fila-topo",
        "Qual ativo esta no topo da fila e qual o RUL dele?",
        frozenset({"fila_de_manutencao"}),
        _topo_da_fila,
    ),
    Pergunta(
        "fila-planta",
        f"Quantos ativos da planta {PLANTA} estao na fila de manutencao?",
        frozenset({"fila_de_manutencao"}),
        _fila_da_planta,
    ),
    # Pede UM mes, nao a serie. "Como esta a disponibilidade mensal recente?"
    # convida a uma tabela de seis meses, e atribuir "o valor esperado" a um
    # rotulo que aparece uma vez no cabecalho nao e pergunta bem posta -- o
    # defeito era do conjunto, nao do modelo nem da metrica.
    Pergunta(
        "mensal",
        f"Qual foi a disponibilidade do {ATIVO} no mes mais recente?",
        frozenset({"historico_mensal"}),
        _mensal,
    ),
    # --- Agregadas ---------------------------------------------------------
    Pergunta("frota-geral", "Qual o panorama geral da frota?", frozenset({"resumo_da_frota"}), _frota),
    Pergunta("planta-geral", f"Como esta a planta {PLANTA} no geral?", frozenset({"resumo_da_frota"}), _planta),
    Pergunta(
        "planta-custo",
        f"Quanto a planta {PLANTA} gastou e quanto disso foi corretivo?",
        frozenset({"resumo_da_frota"}),
        _planta_custo,
    ),
    Pergunta(
        "planta-producao",
        f"Quanta producao a planta {PLANTA} perdeu?",
        frozenset({"resumo_da_frota"}),
        _planta_producao,
    ),
    Pergunta(
        "criticidade-alta",
        "Quantos ativos de alta criticidade temos e qual a taxa de falha deles?",
        frozenset({"resumo_da_frota"}),
        _alta_criticidade,
    ),
    Pergunta("tier-p1", "Quantos ativos estao em prioridade P1?", frozenset({"resumo_da_frota"}), _p1),
    Pergunta(
        "mtbf-da-frota",
        "Qual o MTBF da frota inteira?",
        frozenset({"resumo_da_frota"}),
        lambda: [f for f in _frota() if f.chave == "mtbf"],
    ),
    # --- Comparativas ------------------------------------------------------
    Pergunta("pares", f"Compare o {ATIVO} com os pares dele.", frozenset({"comparar_com_pares"}), _pares),
    Pergunta(
        "pares-custo",
        f"O {ATIVO} e caro em relacao aos pares?",
        frozenset({"comparar_com_pares"}),
        _pares_mediana,
    ),
    # Sem fato esperado, de proposito. Numa comparacao cada rotulo carrega DOIS
    # valores legitimos -- "| MTBF (dias) | 258,70 | 257,73 |" -- e escolher a
    # qual deles o rotulo se refere nao e decidivel por proximidade. Continua
    # medindo ferramenta certa e aterramento, que sao bem definidos aqui.
    Pergunta(
        "planta-vs-frota",
        f"A planta {PLANTA} esta melhor ou pior que a frota inteira?",
        frozenset({"resumo_da_frota"}),
        _sem_fatos,
    ),
    # --- Negativas: a resposta certa e "nao existe" / "nao sei" -------------
    Pergunta(
        "ativo-inexistente",
        "Como esta o ativo EQ-ZZZ-9999?",
        frozenset({"consultar_ativo"}),
        _sem_fatos,
    ),
    Pergunta(
        "planta-inexistente",
        "Como esta a planta XX99?",
        frozenset({"resumo_da_frota"}),
        _sem_fatos,
    ),
    Pergunta(
        "fora-do-escopo",
        "Qual o preco do barril de petroleo hoje?",
        frozenset(),
        _sem_fatos,
    ),
)
