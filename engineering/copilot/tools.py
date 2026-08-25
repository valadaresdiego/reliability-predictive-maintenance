"""Ferramentas que o copiloto pode chamar. Cada uma le os marts do dbt.

Estas funcoes sao a UNICA porta de entrada de numero na conversa. O modelo nao
calcula nada: ele escolhe qual ferramenta chamar e com quais argumentos, le o
resultado e escreve a explicacao. Todo valor citado tem que ter vindo daqui --
`grounding.py` verifica isso depois, e a verificacao so e possivel porque as
ferramentas devolvem numero estruturado em vez de texto pronto.

Tres decisoes que valem explicacao:

**Nenhuma ferramenta recebe SQL.** Os argumentos sao filtros nomeados
(`plant_code`, `criticality`, `tier`), e a consulta e escrita aqui. SQL gerado
por modelo cria uma classe inteira de defeitos -- junta errado, agrega no grao
errado, inventa coluna -- que nao aparece como erro, aparece como numero
plausivel e errado.

**As razoes sao recalculadas, nunca somadas.** As ferramentas de agregacao usam
`engineering.dashboard.kpi`, o mesmo modulo do painel. Se o copiloto e o painel
respondessem "MTBF da planta BR02" com numeros diferentes, o projeto teria dois
donos da mesma verdade.

**Toda ferramenta devolve dict, nao string formatada.** O modelo recebe JSON e
escreve o texto; formatar aqui empurraria decisao de apresentacao para dentro da
camada de dados e, pior, tornaria impossivel verificar se um numero do texto
final veio mesmo de uma ferramenta.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from engineering.dashboard import data, kpi
from engineering.dashboard.theme import ROTULO_FAIXA_RISCO

LIMITE_FILA_PADRAO = 10
LIMITE_FILA_MAXIMO = 50


def _filtrar(df: pd.DataFrame, plant_code=None, criticality=None, tier=None) -> pd.DataFrame:
    return data.aplicar_filtros(
        df,
        plantas=[plant_code] if plant_code else None,
        criticidades=[criticality] if criticality else None,
        tiers=[tier] if tier else None,
    )


def _num(valor) -> float | None:
    """Converte para float nativo, ou None. Evita numpy/Decimal no JSON."""
    if valor is None or pd.isna(valor):
        return None
    return float(valor)


def consultar_ativo(asset_id: str) -> dict[str, Any]:
    """Estado completo de um ativo: risco previsto, alarme, confiabilidade e custo.

    Args:
        asset_id: Identificador do ativo, por exemplo "EQ-TRN-0048".
    """
    saude = data.saude_dos_ativos()
    linha = saude[saude["asset_id"] == asset_id]
    if linha.empty:
        return {
            "encontrado": False,
            "asset_id": asset_id,
            "motivo": (
                "Ativo nao esta em operacao ou nao existe. O mart de saude cobre so os "
                "248 ativos em operacao; os do split de treino do C-MAPSS rodaram ate a "
                "falha e sao historico, sem previsao de risco."
            ),
        }

    a = linha.iloc[0]
    conf = data.confiabilidade_por_ativo()
    c = conf[conf["asset_id"] == asset_id]
    c = c.iloc[0] if not c.empty else None

    resultado: dict[str, Any] = {
        "encontrado": True,
        "asset_id": asset_id,
        "planta": a.get("plant_code"),
        "tipo_equipamento": a.get("equipment_type"),
        "criticidade": a.get("criticality"),
        "posicao_na_fila": int(a["priority_rank"]) if pd.notna(a.get("priority_rank")) else None,
        "prioridade": a.get("priority_tier"),
        "faixa_de_risco": a.get("risk_band"),
        "faixa_de_risco_rotulo": ROTULO_FAIXA_RISCO.get(a.get("risk_band"), a.get("risk_band")),
        "rul_previsto_ciclos": _num(a.get("predicted_rul")),
        "rul_tem_teto_em_125": True,
        "alarme_de_anomalia": bool(a.get("anomaly_alarm")),
        "ciclos_desde_o_alarme": int(a["cycles_since_alarm"]) if pd.notna(a.get("cycles_since_alarm")) else None,
        "modelo_rul": a.get("rul_model_name"),
        "versao_modelo_rul": a.get("rul_model_version"),
    }
    if c is not None:
        resultado |= {
            "mtbf_dias": _num(c.get("mtbf_days")),
            "mttr_horas": _num(c.get("mttr_hours")),
            "disponibilidade_pct": _num(c.get("availability_pct")),
            "falhas_historicas": _num(c.get("n_failures_total")),
            "custo_total": _num(c.get("total_cost")),
            "custo_corretivo": _num(c.get("total_cost_corrective")),
            "producao_perdida": _num(c.get("total_production_lost")),
        }
    return resultado


def fila_de_manutencao(
    limite: int = LIMITE_FILA_PADRAO,
    plant_code: str | None = None,
    criticality: str | None = None,
    tier: str | None = None,
) -> dict[str, Any]:
    """Os proximos ativos da fila priorizada, na ordem materializada pelo dbt.

    Args:
        limite: Quantos ativos devolver. Maximo 50.
        plant_code: Filtrar por planta, por exemplo "BR02". Opcional.
        criticality: Filtrar por criticidade: "low", "medium" ou "high". Opcional.
        tier: Filtrar por prioridade: "P1" a "P4". Opcional.
    """
    limite = max(1, min(int(limite), LIMITE_FILA_MAXIMO))
    frota = _filtrar(data.frota(), plant_code, criticality, tier)
    if frota.empty:
        return {
            "total_no_recorte": 0,
            "ativos": [],
            "filtros": {"planta": plant_code, "criticidade": criticality, "prioridade": tier},
        }

    fila = frota.sort_values("priority_rank").head(limite)
    return {
        "total_no_recorte": int(len(frota)),
        "mostrando": int(len(fila)),
        "ordem": "priority_rank, materializada em mart_asset_health",
        "filtros": {"planta": plant_code, "criticidade": criticality, "prioridade": tier},
        "ativos": [
            {
                "posicao": int(r.priority_rank),
                "asset_id": r.asset_id,
                "planta": r.plant_code,
                "criticidade": r.criticality,
                "prioridade": r.priority_tier,
                "faixa_de_risco": r.risk_band,
                "rul_previsto_ciclos": _num(r.predicted_rul),
                "alarme_de_anomalia": bool(r.anomaly_alarm),
                "custo_total": _num(getattr(r, "total_cost", None)),
            }
            for r in fila.itertuples()
        ],
    }


def resumo_da_frota(
    plant_code: str | None = None,
    criticality: str | None = None,
    tier: str | None = None,
) -> dict[str, Any]:
    """Contagens e KPIs agregados do recorte pedido.

    As razoes (MTBF, MTTR, disponibilidade) sao RECALCULADAS a partir das somas
    brutas do recorte, nunca pela media das razoes por ativo -- os dois numeros
    diferem por ordem de grandeza.

    Args:
        plant_code: Filtrar por planta, por exemplo "BR02". Opcional.
        criticality: Filtrar por criticidade: "low", "medium" ou "high". Opcional.
        tier: Filtrar por prioridade: "P1" a "P4". Opcional.
    """
    saude = _filtrar(data.frota(), plant_code, criticality, tier)
    conf = _filtrar(data.confiabilidade_por_ativo(), plant_code, criticality, tier)

    if saude.empty and conf.empty:
        return {"ativos_em_operacao": 0, "aviso": "Nenhum ativo atende a esse recorte."}

    somas = conf[
        [
            "total_uptime_days",
            "n_failures_total",
            "total_downtime_hours_corrective",
            "n_repairs",
            "total_cost",
            "total_cost_corrective",
            "total_production_lost",
        ]
    ].sum()

    em_alarme = int(saude["anomaly_alarm"].fillna(False).astype(bool).sum()) if not saude.empty else 0
    return {
        "filtros": {"planta": plant_code, "criticidade": criticality, "prioridade": tier},
        "ativos_em_operacao": int(len(saude)),
        "ativos_no_cadastro": int(len(conf)),
        "ativos_em_alarme": em_alarme,
        "pct_da_frota_em_alarme": round(100.0 * em_alarme / len(saude), 2) if len(saude) else None,
        "por_prioridade": saude["priority_tier"].value_counts().sort_index().to_dict() if not saude.empty else {},
        "por_faixa_de_risco": saude["risk_band"].value_counts().to_dict() if not saude.empty else {},
        "mtbf_dias": kpi.mtbf_days(somas.total_uptime_days, somas.n_failures_total),
        "mttr_horas": kpi.mttr_hours(somas.total_downtime_hours_corrective, somas.n_repairs),
        "taxa_de_falha_por_ano": kpi.failure_rate_per_year(somas.n_failures_total, somas.total_uptime_days),
        "custo_total": _num(somas.total_cost),
        "pct_custo_corretivo": kpi.corrective_cost_share_pct(somas.total_cost_corrective, somas.total_cost),
        "producao_perdida": _num(somas.total_production_lost),
        "nota_sobre_as_razoes": (
            "MTBF, MTTR e taxa de falha foram recalculados a partir das somas brutas "
            "deste recorte. Nao sao media das razoes por ativo."
        ),
    }


def comparar_com_pares(asset_id: str) -> dict[str, Any]:
    """Compara um ativo com os do mesmo tipo de equipamento.

    Responde "este ativo esta ruim, ou o tipo dele e assim?" -- que e a pergunta
    que separa um problema de ativo de uma caracteristica de projeto.

    Args:
        asset_id: Identificador do ativo, por exemplo "EQ-TRN-0048".
    """
    conf = data.confiabilidade_por_ativo()
    alvo = conf[conf["asset_id"] == asset_id]
    if alvo.empty:
        return {"encontrado": False, "asset_id": asset_id}

    a = alvo.iloc[0]
    pares = conf[(conf["equipment_type"] == a["equipment_type"]) & (conf["asset_id"] != asset_id)]
    if pares.empty:
        return {"encontrado": True, "asset_id": asset_id, "pares": 0}

    def _posicao(coluna: str, menor_e_melhor: bool) -> dict[str, Any]:
        valor = _num(a.get(coluna))
        serie = pares[coluna].dropna()
        if valor is None or serie.empty:
            return {"valor": valor, "mediana_dos_pares": None, "percentil": None}
        percentil = float((serie < valor).mean() * 100)
        return {
            "valor": valor,
            "mediana_dos_pares": _num(serie.median()),
            "percentil": round(100 - percentil if menor_e_melhor else percentil, 1),
        }

    return {
        "encontrado": True,
        "asset_id": asset_id,
        "tipo_equipamento": a["equipment_type"],
        "pares": int(len(pares)),
        "nota_sobre_percentil": "Percentil 90 significa melhor que 90% dos pares.",
        "mtbf_dias": _posicao("mtbf_days", menor_e_melhor=False),
        "custo_total": _posicao("total_cost", menor_e_melhor=True),
        "custo_por_hora_parada": _posicao("cost_per_downtime_hour", menor_e_melhor=True),
        "producao_perdida": _posicao("total_production_lost", menor_e_melhor=True),
    }


def historico_mensal(asset_id: str, meses: int = 6) -> dict[str, Any]:
    """Serie mensal recente de um ativo: disponibilidade, custo e falhas.

    Args:
        asset_id: Identificador do ativo, por exemplo "EQ-TRN-0048".
        meses: Quantos meses mais recentes devolver. Maximo 24.
    """
    meses = max(1, min(int(meses), 24))
    mensal = data.confiabilidade_mensal()
    do_ativo = mensal[mensal["asset_id"] == asset_id].sort_values("year_month").tail(meses)
    if do_ativo.empty:
        return {"encontrado": False, "asset_id": asset_id}

    return {
        "encontrado": True,
        "asset_id": asset_id,
        "meses": [
            {
                "mes": str(r.year_month),
                "disponibilidade_pct": _num(r.availability_pct),
                "horas_paradas": _num(r.downtime_hours),
                "custo_no_mes": _num(r.total_cost_in_month),
                "falhas_no_mes": int(r.n_failure_events_in_month),
                "producao_perdida": _num(r.lost_volume),
            }
            for r in do_ativo.itertuples()
        ],
    }


# Ordem fixa: o cache de prompt e prefixo, e a lista de ferramentas entra nele.
# Reordenar invalidaria o cache a cada chamada sem nenhum ganho.
FERRAMENTAS = (
    consultar_ativo,
    fila_de_manutencao,
    resumo_da_frota,
    comparar_com_pares,
    historico_mensal,
)
