"""Testa a escolha do provedor: Ollama local, Groq, ou erro claro.

O caso que mais importa e `test_ignora_modelo_sem_tool_calling`: um modelo que
nao suporta ferramentas NAO devolve erro quando recebe `tools` -- ele ignora o
parametro e responde de cabeca. E o pior modo de falha deste projeto, porque
parece sucesso: texto fluente, nenhuma chamada, todo numero inventado. A unica
defesa e nao escolher esse modelo.

Nenhum teste aqui toca a rede: `_tags_do_ollama` e substituido.
"""

from __future__ import annotations

import pytest

from engineering.copilot import providers

QWEN = {"name": "qwen2.5:14b", "capabilities": ["completion", "tools"]}
SEM_FERRAMENTAS = {"name": "llama2:7b", "capabilities": ["completion"]}


@pytest.fixture(autouse=True)
def ambiente_limpo(monkeypatch: pytest.MonkeyPatch):
    """Isola dos envs da maquina de quem roda a suite."""
    for nome in ("COPILOT_PROVEDOR", "GROQ_API_KEY", "GROQ_MODELO", "OLLAMA_MODELO", "OLLAMA_HOST"):
        monkeypatch.delenv(nome, raising=False)


def _ollama_com(monkeypatch: pytest.MonkeyPatch, modelos) -> None:
    monkeypatch.setattr(providers, "_tags_do_ollama", lambda timeout=2.0: modelos)


class TestOllama:
    def test_escolhe_modelo_que_suporta_ferramentas(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, [SEM_FERRAMENTAS, QWEN])
        p = providers.ollama()
        assert p.modelo == "qwen2.5:14b"
        assert p.base_url.endswith("/v1")
        assert p.local

    def test_ignora_modelo_sem_tool_calling(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Modelo sem `tools` ignora o parametro e responde de cabeca."""
        _ollama_com(monkeypatch, [SEM_FERRAMENTAS])
        assert providers.ollama() is None

    def test_servidor_fora_do_ar_devolve_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, None)
        assert providers.ollama() is None

    def test_env_escolhe_o_modelo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, [QWEN])
        monkeypatch.setenv("OLLAMA_MODELO", "mistral-nemo")
        assert providers.ollama().modelo == "mistral-nemo"

    def test_host_customizado(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, [QWEN])
        monkeypatch.setenv("OLLAMA_HOST", "http://gpu-box:11434/")
        assert providers.ollama().base_url == "http://gpu-box:11434/v1"

    def test_api_key_e_placeholder(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """O Ollama nao autentica, mas o cliente OpenAI exige o campo."""
        _ollama_com(monkeypatch, [QWEN])
        assert providers.ollama().api_key


class TestGroq:
    def test_sem_chave_devolve_none(self) -> None:
        assert providers.groq() is None

    def test_com_chave_usa_o_modelo_padrao(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
        p = providers.groq()
        assert p.modelo == providers.GROQ_MODELO_PADRAO
        assert p.base_url == providers.GROQ_URL
        assert not p.local

    def test_env_escolhe_o_modelo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
        monkeypatch.setenv("GROQ_MODELO", "llama-3.1-8b-instant")
        assert providers.groq().modelo == "llama-3.1-8b-instant"


class TestDeteccao:
    def test_ollama_tem_preferencia(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Local primeiro: sem custo por token e sem dado de operacao saindo da rede."""
        _ollama_com(monkeypatch, [QWEN])
        monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
        assert providers.detectar().nome == "ollama"

    def test_cai_para_groq_sem_ollama(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, None)
        monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
        assert providers.detectar().nome == "groq"

    def test_sem_nenhum_levanta_com_instrucao(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, None)
        with pytest.raises(providers.ProvedorIndisponivel, match="ollama pull"):
            providers.detectar()

    def test_forcar_groq_nao_cai_no_ollama(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Forcado tem que falhar, nao trocar de provedor em silencio."""
        _ollama_com(monkeypatch, [QWEN])
        monkeypatch.setenv("COPILOT_PROVEDOR", "groq")
        with pytest.raises(providers.ProvedorIndisponivel, match="GROQ_API_KEY"):
            providers.detectar()

    def test_forcar_ollama_nao_cai_na_groq(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, None)
        monkeypatch.setenv("COPILOT_PROVEDOR", "ollama")
        monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
        with pytest.raises(providers.ProvedorIndisponivel, match="tool calling"):
            providers.detectar()

    def test_provedor_desconhecido_e_erro(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("COPILOT_PROVEDOR", "openai")
        with pytest.raises(providers.ProvedorIndisponivel, match="nao e reconhecido"):
            providers.detectar()

    def test_disponivel_devolve_none_em_vez_de_levantar(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A UI precisa perguntar sem se defender de excecao."""
        _ollama_com(monkeypatch, None)
        assert providers.disponivel() is None

    def test_descricao_diz_onde_roda(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _ollama_com(monkeypatch, [QWEN])
        assert "local" in providers.detectar().descricao()
