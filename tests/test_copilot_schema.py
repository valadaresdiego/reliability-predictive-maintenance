"""Testa o gerador de JSON Schema das ferramentas.

Este modulo substitui o que o decorador `@beta_tool` do SDK da Anthropic fazia
sozinho, e por isso precisa de teste proprio: se ele emitir um schema errado, o
sintoma nao e excecao -- e o modelo chamando a ferramenta com o argumento
errado, ou nao chamando.

O ultimo bloco (`TestFerramentasReais`) e o que amarra o gerador as ferramentas
de verdade: renomear um parametro em `tools.py` sem atualizar o docstring
quebraria aqui, nao em producao.
"""

from __future__ import annotations

from engineering.copilot import schema
from engineering.copilot.tools import FERRAMENTAS, consultar_ativo, fila_de_manutencao, resumo_da_frota


def exemplo(obrigatorio: str, numero: int = 3, opcional: str | None = None, chave: bool = False) -> dict:
    """Resumo curto da ferramenta.

    Um paragrafo extra que explica quando usar. Modelo pequeno decide pela
    descricao, entao isto tem que chegar inteiro.

    Args:
        obrigatorio: O que e obrigatorio.
        numero: Quantos.
        opcional: Um filtro qualquer. Opcional.
        chave: Liga alguma coisa.
    """
    return {}


class TestDocstring:
    def test_descricao_inclui_os_paragrafos_de_contexto(self) -> None:
        """So o resumo nao basta: o contexto e o que faz o modelo escolher certo."""
        descricao, _ = schema.descricao_e_args(exemplo)
        assert descricao.startswith("Resumo curto")
        assert "Modelo pequeno decide" in descricao

    def test_descricao_para_antes_de_args(self) -> None:
        descricao, _ = schema.descricao_e_args(exemplo)
        assert "obrigatorio:" not in descricao

    def test_cada_parametro_tem_sua_descricao(self) -> None:
        _, args = schema.descricao_e_args(exemplo)
        assert args["obrigatorio"] == "O que e obrigatorio."
        assert args["opcional"] == "Um filtro qualquer. Opcional."

    def test_descricao_multilinha_e_juntada(self) -> None:
        _, args = schema.descricao_e_args(resumo_da_frota)
        assert args["plant_code"].endswith("Opcional.")


class TestSchema:
    def test_nome_e_formato_openai(self) -> None:
        s = schema.para_openai(exemplo)
        assert s["type"] == "function"
        assert s["function"]["name"] == "exemplo"

    def test_tipos_python_viram_tipos_json(self) -> None:
        propriedades = schema.para_openai(exemplo)["function"]["parameters"]["properties"]
        assert propriedades["obrigatorio"]["type"] == "string"
        assert propriedades["numero"]["type"] == "integer"
        assert propriedades["chave"]["type"] == "boolean"

    def test_parametro_opcional_aceita_null(self) -> None:
        """Regressao: a Groq devolvia 400 em toda pergunta sobre a frota inteira.

        O modelo manda `{"criticality": null, "plant_code": null, "tier": null}`
        e a Groq valida a tool call contra o schema ANTES de executar. Com
        `"type": "string"` puro: `expected string, but got null`, e a resposta
        morria. O Ollama nao valida, entao o bug existia em um provedor so.
        """
        propriedades = schema.para_openai(exemplo)["function"]["parameters"]["properties"]
        assert propriedades["opcional"]["type"] == ["string", "null"]

    def test_default_concreto_nao_ganha_null(self) -> None:
        """Omitir ja diz "use o padrao" -- null seria um segundo jeito do mesmo."""
        propriedades = schema.para_openai(exemplo)["function"]["parameters"]["properties"]
        assert propriedades["numero"]["type"] == "integer"

    def test_so_o_sem_default_e_obrigatorio(self) -> None:
        parametros = schema.para_openai(exemplo)["function"]["parameters"]
        assert parametros["required"] == ["obrigatorio"]

    def test_default_entra_na_descricao(self) -> None:
        """Modelo pequeno ignora a chave `default`; a frase ele le."""
        propriedades = schema.para_openai(exemplo)["function"]["parameters"]["properties"]
        assert "Padrao: 3." in propriedades["numero"]["description"]

    def test_proibe_argumento_extra(self) -> None:
        """Sem isso, "plant" em vez de "plant_code" vira filtro que nao filtra."""
        parametros = schema.para_openai(exemplo)["function"]["parameters"]
        assert parametros["additionalProperties"] is False

    def test_catalogo_devolve_schemas_e_mapa(self) -> None:
        esquemas, mapa = schema.catalogo([exemplo, consultar_ativo])
        assert [e["function"]["name"] for e in esquemas] == ["exemplo", "consultar_ativo"]
        assert mapa["consultar_ativo"] is consultar_ativo


class TestFerramentasReais:
    def test_toda_ferramenta_gera_schema_valido(self) -> None:
        for funcao in FERRAMENTAS:
            s = schema.para_openai(funcao)
            assert s["function"]["description"], f"{funcao.__name__} sem descricao"
            for nome, propriedade in s["function"]["parameters"]["properties"].items():
                assert propriedade.get("description"), f"{funcao.__name__}.{nome} sem descricao"

    def test_argumento_documentado_bate_com_a_assinatura(self) -> None:
        """Docstring desatualizado deixa o modelo sem saber o que passar."""
        import inspect

        for funcao in FERRAMENTAS:
            _, documentados = schema.descricao_e_args(funcao)
            assinatura = set(inspect.signature(funcao).parameters)
            assert set(documentados) == assinatura, funcao.__name__

    def test_filtros_da_fila_sao_opcionais(self) -> None:
        parametros = schema.para_openai(fila_de_manutencao)["function"]["parameters"]
        assert parametros["required"] == []

    def test_todo_filtro_das_ferramentas_reais_aceita_null(self) -> None:
        """O caso do 400 da Groq, verificado nas ferramentas de verdade."""
        for funcao in (fila_de_manutencao, resumo_da_frota):
            propriedades = schema.para_openai(funcao)["function"]["parameters"]["properties"]
            for nome in ("plant_code", "criticality", "tier"):
                assert propriedades[nome]["type"] == ["string", "null"], f"{funcao.__name__}.{nome}"

    def test_resumo_da_frota_avisa_que_recalcula(self) -> None:
        """E o que impede o modelo de somar as razoes por conta propria."""
        descricao = schema.para_openai(resumo_da_frota)["function"]["description"]
        assert "RECALCULADAS" in descricao
