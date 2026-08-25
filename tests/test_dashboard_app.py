"""Executa as tres paginas do painel de ponta a ponta, sem banco.

`AppTest` roda o script do Streamlit de verdade -- renderiza widgets, resolve
os graficos Altair, executa os `groupby` -- e falha se qualquer coisa levantar
excecao. A camada de dados e substituida por quadros sinteticos, entao a suite
continua offline, como o resto do projeto.

E o teste que o Power BI nao tinha equivalente: la, "abre sem erro?" so era
respondivel abrindo o Desktop na mao.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from engineering.copilot import providers
from engineering.dashboard import data, kpi, ui

# Caminhos ABSOLUTOS, e nao relativos ao diretorio de trabalho.
#
# `AppTest.from_file` resolve caminho relativo contra o ARQUIVO QUE CHAMA, nao
# contra o CWD -- entao "engineering/dashboard/app.py" virava
# "tests/engineering/dashboard/app.py". E o comportamento mudou de versao: com
# streamlit 1.51 (local) passava, com 1.62 (o que o CI resolve a partir de
# ">=1.44") quebrava. Doze runs vermelhos e nenhuma falha local.
#
# Absoluto e imune as duas coisas -- a versao e o diretorio de onde o pytest
# roda -- e por isso e preferivel a pinar o streamlit: o painel funciona nas
# duas versoes, era so o teste que dependia de uma ambiguidade.
RAIZ_PAINEL = Path(__file__).resolve().parents[1] / "engineering" / "dashboard"
TEMPO_LIMITE = 60
N_ATIVOS = 12

PAGINA_FILA = str(RAIZ_PAINEL / "app.py")
PAGINA_CONFIABILIDADE = str(RAIZ_PAINEL / "pages" / "2_Confiabilidade.py")
PAGINA_CUSTOS = str(RAIZ_PAINEL / "pages" / "3_Custos.py")
PAGINA_COPILOTO = str(RAIZ_PAINEL / "pages" / "4_Copiloto.py")
PAGINAS = [PAGINA_FILA, PAGINA_CONFIABILIDADE, PAGINA_CUSTOS, PAGINA_COPILOTO]


def _cadastro(n: int = N_ATIVOS) -> pd.DataFrame:
    """Cadastro unico, reusado por TODOS os marts sinteticos.

    Os quatro marts reais carregam `equipment_type`, `plant_code` e
    `criticality`, cada um herdado de `dim_asset`. Reproduzir isso importa por
    dois motivos:

    1. Um ativo tem que estar na MESMA planta em todas as tabelas, senao o teste
       de filtro compara populacoes diferentes e nao prova nada.
    2. Foi justamente a ausencia dessas colunas nos primeiros fixtures que
       escondeu um bug real: juntar o mart mensal com o cadastro criava
       `plant_code_x`/`_y`, e o filtro parava de funcionar em silencio.
    """
    rng = np.random.default_rng(3)
    return pd.DataFrame(
        {
            "asset_id": [f"AT-{i:03d}" for i in range(n)],
            "equipment_type": rng.choice(["gas_turbine", "injection_pump"], n),
            "plant_code": rng.choice(["PL01", "PL02", "PL03"], n),
            "criticality": rng.choice(["low", "medium", "high"], n),
        }
    )


def _saude(n: int = N_ATIVOS) -> pd.DataFrame:
    """Espelha `mart_asset_health`, que ja vem com cadastro e `total_cost`."""
    rng = np.random.default_rng(42)
    return _cadastro(n).assign(
        scored_at_cycle=rng.integers(50, 300, n),
        predicted_rul=rng.uniform(5, 125, n),
        anomaly_alarm=rng.random(n) > 0.6,
        anomaly_alarm_cycle=rng.integers(10, 200, n),
        cycles_since_alarm=rng.integers(0, 40, n),
        fault_mode_cluster=rng.integers(0, 2, n),
        fault_mode_deviation=rng.uniform(0, 3, n),
        risk_band=rng.choice(["low", "medium", "high", "critical"], n),
        priority_tier=rng.choice(["P1", "P2", "P3", "P4"], n),
        priority_rank=range(1, n + 1),
        total_cost=rng.uniform(10_000, 500_000, n),
        rul_model_name="gbt",
        rul_model_version="1",
        scored_at=pd.Timestamp("2026-08-01"),
    )


def _ativos(n: int = N_ATIVOS) -> pd.DataFrame:
    """Espelha `mart_reliability_by_asset`: somas brutas e razoes por ativo."""
    rng = np.random.default_rng(7)
    uptime = rng.uniform(100, 2000, n)
    # Inclui zero de proposito: exercita o caminho "razao indefinida".
    falhas = rng.integers(0, 6, n)
    return _cadastro(n).assign(
        n_failures_total=falhas,
        total_uptime_days=uptime,
        mtbf_days=np.where(falhas > 0, uptime / np.maximum(falhas, 1), np.nan),
        n_repairs=rng.integers(0, 8, n),
        total_downtime_hours_corrective=rng.uniform(1, 200, n),
        mttr_hours=rng.uniform(2, 40, n),
        availability_pct=rng.uniform(90, 100, n),
        total_cost=rng.uniform(10_000, 500_000, n),
        total_cost_preventive=rng.uniform(1_000, 50_000, n),
        total_cost_predictive=rng.uniform(1_000, 30_000, n),
        total_cost_corrective=rng.uniform(1_000, 400_000, n),
        cost_per_downtime_hour=rng.uniform(100, 9_000, n),
        failure_rate_per_year=rng.uniform(0, 5, n),
        total_production_lost=rng.uniform(0, 8_000, n),
    )


def _mensal(n: int = N_ATIVOS, meses: int = 6) -> pd.DataFrame:
    """Espelha `mart_reliability_monthly`, que TAMBEM carrega o cadastro."""
    rng = np.random.default_rng(11)
    cadastro = _cadastro(n)
    linhas = []
    for _, ativo in cadastro.iterrows():
        for m in range(meses):
            linhas.append(
                {
                    "asset_id": ativo.asset_id,
                    "equipment_type": ativo.equipment_type,
                    "plant_code": ativo.plant_code,
                    "criticality": ativo.criticality,
                    "year_month": pd.Timestamp("2026-01-01") + pd.DateOffset(months=m),
                    "planned_volume": rng.uniform(1000, 5000),
                    "produced_volume": rng.uniform(800, 5000),
                    "lost_volume": rng.uniform(0, 500),
                    "downtime_hours": rng.uniform(0, 60),
                    "days_in_month": 30,
                    "n_failure_events_in_month": int(rng.integers(0, 3)),
                    "total_cost_in_month": rng.uniform(0, 60_000),
                    "availability_pct": rng.uniform(90, 100),
                }
            )
    return pd.DataFrame(linhas)


def _custos(n: int = N_ATIVOS) -> pd.DataFrame:
    """Espelha `mart_maintenance_cost_breakdown`, grao `asset_id x cost_element`."""
    rng = np.random.default_rng(13)
    elementos = [
        ("600100", "labor"),
        ("600200", "contractor"),
        ("610100", "material"),
        ("620100", "services"),
    ]
    cadastro = _cadastro(n)
    linhas = [
        {
            "asset_id": ativo.asset_id,
            "equipment_type": ativo.equipment_type,
            "plant_code": ativo.plant_code,
            "criticality": ativo.criticality,
            "cost_element": elemento,
            "cost_category": categoria,
            "n_cost_lines": int(rng.integers(1, 20)),
            "total_amount": float(rng.uniform(500, 90_000)),
            "amount_preventive": float(rng.uniform(0, 20_000)),
            "amount_predictive": float(rng.uniform(0, 10_000)),
            "amount_corrective": float(rng.uniform(0, 60_000)),
            "amount_breakdown": float(rng.uniform(0, 60_000)),
            "pct_of_asset_cost": float(rng.uniform(1, 60)),
        }
        for _, ativo in cadastro.iterrows()
        for elemento, categoria in elementos
    ]
    return pd.DataFrame(linhas)


@pytest.fixture(autouse=True)
def _dados_sinteticos(monkeypatch: pytest.MonkeyPatch) -> None:
    """Substitui a camada de leitura para a suite nunca tocar o banco."""
    monkeypatch.setattr(data, "saude_dos_ativos", _saude)
    monkeypatch.setattr(data, "confiabilidade_por_ativo", _ativos)
    monkeypatch.setattr(data, "confiabilidade_mensal", _mensal)
    monkeypatch.setattr(data, "custo_por_elemento", _custos)


@pytest.fixture(autouse=True)
def _sem_provedor_de_modelo(monkeypatch: pytest.MonkeyPatch) -> None:
    """A suite nunca fala com Ollama nem com a Groq.

    Sem isto, a pagina do copiloto renderizaria diferente conforme a maquina de
    quem roda o teste ja tem um Ollama no ar -- e o resultado dependeria do
    ambiente em vez do codigo.
    """
    monkeypatch.setattr(providers, "disponiveis", list)


@pytest.mark.parametrize("pagina", PAGINAS)
def test_pagina_roda_sem_excecao(pagina: str) -> None:
    app = AppTest.from_file(pagina, default_timeout=TEMPO_LIMITE).run()
    assert not app.exception, [e.value for e in app.exception]


def test_pagina_inicial_mostra_indicadores_e_fila() -> None:
    app = AppTest.from_file(PAGINA_FILA, default_timeout=TEMPO_LIMITE).run()
    rotulos = {m.label for m in app.metric}
    assert {"Ativos em operacao", "Ativos em P1"} <= rotulos
    assert len(app.dataframe) >= 1


class TestPaginaDoCopiloto:
    """A pagina tem dois estados, e os dois precisam abrir sem excecao.

    Antes da troca para modelo aberto ela nem entrava nesta suite: dependia de
    uma credencial que o ambiente de teste nao tem. Com Ollama/Groq o estado
    "sem provedor" virou um caminho normal da UI, entao da para exercitar os
    dois.
    """

    OLLAMA = providers.Provedor("ollama", "http://x/v1", "k", "qwen2.5:14b", 30.0)
    GROQ = providers.Provedor("groq", "https://y/v1", "gsk", "llama-3.3-70b-versatile", 30.0)

    def _com(self, monkeypatch: pytest.MonkeyPatch, *opcoes: providers.Provedor):
        monkeypatch.setattr(providers, "disponiveis", lambda: list(opcoes))
        return AppTest.from_file(PAGINA_COPILOTO, default_timeout=TEMPO_LIMITE).run()

    def test_sem_provedor_explica_os_dois_caminhos(self) -> None:
        app = AppTest.from_file(PAGINA_COPILOTO, default_timeout=TEMPO_LIMITE).run()
        assert not app.exception, [e.value for e in app.exception]

        avisos = " ".join(e.value for e in app.error)
        assert "ollama pull" in avisos
        assert "GROQ_API_KEY" in avisos

    def test_um_provedor_mostra_o_modelo_sem_seletor(self, monkeypatch: pytest.MonkeyPatch) -> None:
        app = self._com(monkeypatch, self.OLLAMA)
        assert not app.exception, [e.value for e in app.exception]
        assert not app.error

        # Qual modelo respondeu e parte da resposta, nao rodape: com modelo
        # aberto a qualidade varia por modelo, e o leitor precisa saber qual.
        assert any("qwen2.5:14b" in c.value for c in app.caption)
        assert app.chat_input
        assert not app.selectbox, "com uma opcao so, escolher nao e escolha"

    def test_dois_provedores_viram_escolha_na_tela(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A troca nao e cosmetica: muda latencia E se o dado sai da rede."""
        app = self._com(monkeypatch, self.OLLAMA, self.GROQ)
        assert not app.exception, [e.value for e in app.exception]

        seletor = app.selectbox[0]
        assert len(seletor.options) == 2
        rotulos = " ".join(seletor.options)
        assert "qwen2.5:14b" in rotulos and "llama-3.3-70b-versatile" in rotulos
        # O rotulo carrega a consequencia, nao so o nome do modelo.
        assert "local" in rotulos and "nuvem" in rotulos

    def test_escolher_a_groq_troca_o_provedor(self, monkeypatch: pytest.MonkeyPatch) -> None:
        app = self._com(monkeypatch, self.OLLAMA, self.GROQ)
        alvo = next(o for o in app.selectbox[0].options if "llama" in o)
        app.selectbox[0].select(alvo).run()

        assert not app.exception, [e.value for e in app.exception]
        assert app.session_state["copiloto_provedor"] == alvo


def test_filtro_sem_resultado_avisa_em_vez_de_quebrar() -> None:
    """Recorte vazio precisa avisar, nao estourar um groupby vazio."""
    app = AppTest.from_file(PAGINA_FILA, default_timeout=TEMPO_LIMITE).run()
    app.multiselect(key="filtro_plantas").select("PL01")
    app.multiselect(key="filtro_tiers").select("P1")
    app.multiselect(key="filtro_criticidades").select("low")
    app.run()
    assert not app.exception, [e.value for e in app.exception]


class TestFiltrosRealmenteFiltram:
    """Regressao: o filtro precisa ENCONTRAR a coluna que vai filtrar.

    O bug original: o mart mensal ja traz `plant_code`, e juntar com o cadastro
    criava `plant_code_x`/`plant_code_y`. `aplicar_filtros` procurava
    `plant_code`, nao achava, e devolvia tudo -- sem erro, sem aviso, com o
    numero errado na tela.
    """

    def test_marts_nao_geram_colunas_com_sufixo(self) -> None:
        for quadro in (_saude(), _ativos(), _mensal(), _custos()):
            sufixadas = [c for c in quadro.columns if c.endswith(("_x", "_y"))]
            assert not sufixadas, sufixadas

    @pytest.mark.parametrize("construtor", [_saude, _ativos, _mensal, _custos])
    def test_filtro_de_planta_reduz_o_recorte(self, construtor) -> None:
        completo = construtor()
        recorte = data.aplicar_filtros(completo, plantas=["PL01"])
        assert 0 < len(recorte) < len(completo)
        assert set(recorte["plant_code"].unique()) == {"PL01"}

    def test_disponibilidade_muda_quando_a_planta_muda(self) -> None:
        """Se o filtro nao pegasse, o numero seria identico nos dois recortes."""
        app = AppTest.from_file(PAGINA_CONFIABILIDADE, default_timeout=TEMPO_LIMITE).run()
        sem_filtro = next(m.value for m in app.metric if m.label == "Disponibilidade")

        app.multiselect(key="filtro_plantas").select("PL01")
        app.run()
        assert not app.exception, [e.value for e in app.exception]
        com_filtro = next(m.value for m in app.metric if m.label == "Disponibilidade")

        assert sem_filtro != com_filtro


def test_razoes_do_painel_nao_saem_da_media_das_colunas() -> None:
    """O MTBF exibido tem que vir das somas, nao da media de `mtbf_days`."""
    ativos = _ativos()
    media_da_coluna = ativos["mtbf_days"].mean()
    recalculado = kpi.mtbf_days(ativos["total_uptime_days"].sum(), ativos["n_failures_total"].sum())
    assert recalculado is not None
    assert recalculado != pytest.approx(media_da_coluna)

    app = AppTest.from_file(PAGINA_CONFIABILIDADE, default_timeout=TEMPO_LIMITE).run()
    assert not app.exception, [e.value for e in app.exception]
    mtbf_exibido = next(m.value for m in app.metric if m.label == "MTBF")
    # Usa o formatador do painel em vez de repetir a mascara aqui: senao o
    # teste passa a testar a formatacao, e quebra a cada ajuste cosmetico.
    assert mtbf_exibido == ui.formatar_numero(recalculado, 1, " d")


def test_opcoes_de_filtro_vem_das_populacoes_certas() -> None:
    """Plantas saem da frota inteira; tiers so existem para quem esta em operacao."""
    opcoes = data.opcoes_de_filtro()
    assert set(opcoes["plantas"]) == set(_ativos()["plant_code"].unique())
    assert set(opcoes["tiers"]) <= {"P1", "P2", "P3", "P4"}
