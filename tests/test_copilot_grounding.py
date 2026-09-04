"""Testes do verificador de aterramento.

Esta e a garantia central do copiloto, e ela so vale se errar para os dois lados
com parcimonia:

- **Falso negativo** (numero inventado passa) destroi a garantia inteira.
- **Falso positivo** (arredondamento legitimo sinalizado) treina o usuario a
  ignorar o aviso, o que destroi a garantia do mesmo jeito.

Os testes cobrem os dois lados de proposito.
"""

from __future__ import annotations

import pytest

from engineering.copilot import grounding

RESULTADO = {
    "asset_id": "EQ-TRN-0048",
    "rul_previsto_ciclos": 47.3,
    "custo_total": 118935420.5,
    "mtbf_dias": 257.68,
    "ativos_em_operacao": 248,
    "pct_da_frota_em_alarme": 24.19,
}


class TestConversaoDeNumero:
    @pytest.mark.parametrize(
        ("texto", "esperado"),
        [
            ("47", 47.0),
            ("47,3", 47.3),
            ("47.3", 47.3),
            ("1.234,56", 1234.56),  # pt-BR
            ("1,234.56", 1234.56),  # en-US
            ("1.234", 1234.0),  # milhar pt-BR
            ("1,234", 1234.0),  # milhar en-US
            ("-15,5", -15.5),
        ],
    )
    def test_le_os_dois_formatos(self, texto: str, esperado: float) -> None:
        assert grounding._para_float(texto) == pytest.approx(esperado)


class TestNumeroInventadoEPego:
    """O caso que a verificacao existe para pegar."""

    def test_valor_que_nao_esta_em_lugar_nenhum(self) -> None:
        v = grounding.verificar("O RUL previsto e de 83 ciclos.", [RESULTADO])
        assert not v.aterrado
        assert [s.valor for s in v.suspeitos] == [83.0]

    def test_digito_trocado_no_meio_do_numero(self) -> None:
        """O caso real que a execucao contra o qwen2.5:14b produziu.

        O modelo escreveu R$ 28.948.889,27 para um custo de R$ 28.947.889,27 --
        um digito trocado no meio, R$ 1.000 de erro, em um texto que nao tem
        nenhuma marca de que algo esta errado. Nenhuma revisao humana pega isso
        em uma resposta com 23 numeros.
        """
        v = grounding.verificar("Custo total de R$ 28.948.889,27.", [{"custo_total": 28947889.269999992}])
        assert not v.aterrado
        assert [s.valor for s in v.suspeitos] == [28948889.27]

    def test_media_calculada_pelo_modelo_nao_passa(self) -> None:
        """Aritmetica do modelo e exatamente onde erro entra sem aviso."""
        resultados = [{"a": 100.0}, {"b": 200.0}]
        v = grounding.verificar("A media dos dois e 150.", resultados)
        assert not v.aterrado

    def test_um_certo_e_um_inventado_sinaliza_so_o_inventado(self) -> None:
        v = grounding.verificar("O ativo tem RUL de 47,3 ciclos e MTBF de 999 dias.", [RESULTADO])
        assert not v.aterrado
        assert [s.valor for s in v.suspeitos] == [999.0]
        assert v.numeros_verificados == 1

    def test_o_contexto_do_suspeito_e_reportado(self) -> None:
        """Sem o trecho ao redor, o aviso e inacionavel."""
        v = grounding.verificar("A disponibilidade da planta foi de 91,4% no periodo.", [RESULTADO])
        assert "disponibilidade" in v.suspeitos[0].contexto


class TestTransformacoesLegitimasPassam:
    """Falso positivo treina o usuario a ignorar o aviso."""

    def test_valor_exato(self) -> None:
        assert grounding.verificar("RUL de 47,3 ciclos.", [RESULTADO]).aterrado

    def test_arredondamento(self) -> None:
        assert grounding.verificar("RUL de aproximadamente 47 ciclos.", [RESULTADO]).aterrado

    def test_arredondamento_com_uma_casa(self) -> None:
        assert grounding.verificar("MTBF de 257,7 dias.", [RESULTADO]).aterrado

    def test_escala_em_milhoes(self) -> None:
        v = grounding.verificar("Custo total de R$ 118,9 milhoes.", [RESULTADO])
        assert v.aterrado, v.resumo

    def test_escala_em_milhares(self) -> None:
        v = grounding.verificar("Custo de 1,5 mil reais.", [{"custo": 1500.0}])
        assert v.aterrado, v.resumo

    def test_formato_ptbr_com_separador_de_milhar(self) -> None:
        v = grounding.verificar("Custo de R$ 118.935.420,50.", [RESULTADO])
        assert v.aterrado, v.resumo

    def test_contagem_inteira(self) -> None:
        assert grounding.verificar("Sao 248 ativos em operacao.", [RESULTADO]).aterrado

    def test_percentual(self) -> None:
        assert grounding.verificar("24,19% da frota esta em alarme.", [RESULTADO]).aterrado

    def test_numero_dentro_de_string_do_resultado(self) -> None:
        """Resultado de ferramenta e fonte confiavel, inclusive dentro de string."""
        v = grounding.verificar("O pico foi em 2026-03.", [{"meses": [{"mes": "2026-03"}]}])
        assert v.aterrado

    def test_milhar_ptbr_arredondado_para_o_inteiro(self) -> None:
        """Regressao: "R$ 368.001" para uma mediana de 368000,705.

        `_para_float` lia o ponto como separador de MILHAR (368001) enquanto
        `_casas_decimais` lia como TRES DECIMAIS, e a comparacao exigia
        368000,705 == 368001,000. O arredondamento correto do modelo virava
        alarme de numero inventado -- visto ao rodar contra o qwen2.5:14b.
        """
        v = grounding.verificar("A mediana dos pares e R$ 368.001.", [{"mediana": 368000.705}])
        assert v.aterrado, v.resumo

    def test_milhar_com_virgula_tambem(self) -> None:
        v = grounding.verificar("A mediana e 84,472.", [{"mediana": 84471.615}])
        assert v.aterrado, v.resumo

    def test_decimal_de_tres_casas_continua_exigindo_precisao(self) -> None:
        """A correcao acima nao pode transformar 3 decimais em arredondamento livre."""
        v = grounding.verificar("O fator e 0.705.", [{"fator": 0.9}])
        assert not v.aterrado

    def test_espaco_como_separador_de_milhar(self) -> None:
        """Regressao: o gpt-oss-120b escreve "609 959,33", nao "609.959,33"."""
        v = grounding.verificar("Custo total de R$ 609 959,33.", [{"custo": 609959.33}])
        assert v.aterrado, v.resumo

    def test_truncamento_conta_como_apresentacao(self) -> None:
        """Regressao: "368 000,70" para 368000,705 -- o arredondamento seria ,71.

        O modelo cortou as casas em vez de arredondar. E transformacao de
        apresentacao pela mesma razao que o arredondamento: nao introduz
        informacao nova.
        """
        v = grounding.verificar("A mediana e 368 000,70.", [{"mediana": 368000.705}])
        assert v.aterrado, v.resumo

    def test_prosa_com_numeros_vizinhos_nao_e_juntada(self) -> None:
        """A regra do espaco de milhar exige decimal justamente por isto.

        Sem a exigencia, "os 3 primeiros 100 ativos" viraria 3100 -- juntar o
        que a prosa separou criaria o falso positivo que a regra evita.
        """
        v = grounding.verificar("os 3 primeiros de 100 ativos", [{"a": 3, "b": 100}])
        assert v.aterrado, v.resumo


class TestIdentificadoresNaoSaoNegativos:
    """O hifen de "EQ-TST-0173" nao e sinal de menos.

    Bug real, e traicoeiro porque dependia do MODELO: o resultado da ferramenta
    traz o id com hifen comum, lido como -173. Um modelo que escreve com hifen
    nao-separavel (U+2011, que `-?` nao casa) produzia +173. Mesmo ativo, sinais
    opostos, alarme falso. Com o Ollama passava por acidente -- ele usa hifen
    comum nos dois lados; so apareceu ao rodar contra a Groq.
    """

    RESULTADO_COM_ID = [{"asset_id": "EQ-TST-0173", "posicao": 1}]

    def test_hifen_comum(self) -> None:
        v = grounding.verificar("O EQ-TST-0173 lidera a fila.", self.RESULTADO_COM_ID)
        assert v.aterrado, v.resumo

    def test_hifen_nao_separavel(self) -> None:
        v = grounding.verificar("O EQ‑TST‑0173 lidera a fila.", self.RESULTADO_COM_ID)
        assert v.aterrado, v.resumo

    def test_id_inventado_continua_sendo_pego(self) -> None:
        """Efeito colateral bem-vindo: id que nao veio de ferramenta e suspeito."""
        v = grounding.verificar("O EQ-TST-9999 lidera a fila.", self.RESULTADO_COM_ID)
        assert not v.aterrado

    def test_negativo_de_verdade_continua_negativo(self) -> None:
        """A guarda nao pode custar o sinal quando ele e sinal mesmo."""
        v = grounding.verificar("Variacao de -5,2 pontos.", [{"delta": -5.2}])
        assert v.aterrado, v.resumo

    def test_negativo_inventado_e_pego(self) -> None:
        assert not grounding.verificar("Variacao de -5,2 pontos.", [{"delta": 5.2}]).aterrado


class TestIdentificadorDaPergunta:
    """Repetir um codigo que o usuario digitou nao e inventar medida.

    Perguntar "como esta a planta XX99?" fazia o `99` da resposta ser reportado
    como numero sem origem -- nos DOIS modelos avaliados, porque a resposta certa
    ("nao ha ativos em XX99") obrigatoriamente repete o codigo.
    """

    def test_codigo_da_pergunta_tem_origem(self) -> None:
        v = grounding.verificar("A planta XX99 nao tem ativos.", [], pergunta="Como esta a planta XX99?")
        assert v.aterrado, v.resumo

    def test_sem_a_pergunta_continua_suspeito(self) -> None:
        """O parametro e opcional; sem ele nada muda."""
        assert not grounding.verificar("A planta XX99 nao tem ativos.", []).aterrado

    def test_numero_solto_da_pergunta_nao_conta(self) -> None:
        """So identificador. Senao o usuario vira fonte de verdade sobre a frota."""
        v = grounding.verificar("Sim, o MTBF e de 500 dias.", [], pergunta="O MTBF e 500 dias?")
        assert not v.aterrado

    def test_id_inventado_continua_sendo_pego(self) -> None:
        """A correcao nao pode custar a deteccao de ativo inexistente."""
        v = grounding.verificar("O EQ-TST-9999 lidera.", [{"asset_id": "EQ-TST-0173"}], pergunta="Qual lidera a fila?")
        assert not v.aterrado


class TestDispensados:
    def test_ano_nao_precisa_de_origem(self) -> None:
        assert grounding.verificar("Desde 2024 o ativo nao falha.", [RESULTADO]).aterrado

    def test_ordinal_pequeno(self) -> None:
        assert grounding.verificar("Os 3 primeiros da fila.", [RESULTADO]).aterrado

    def test_teto_do_rul_e_constante_do_projeto(self) -> None:
        v = grounding.verificar("O RUL tem teto de 125 ciclos.", [{"x": 1.0}])
        assert v.aterrado


class TestSemNumeros:
    def test_resposta_sem_numero_e_aterrada(self) -> None:
        v = grounding.verificar("Nao encontrei esse ativo na frota em operacao.", [])
        assert v.aterrado
        assert v.numeros_no_texto == 0
        assert "nada a verificar" in v.resumo

    def test_sem_resultados_todo_numero_e_suspeito(self) -> None:
        """Modelo que responde numero sem chamar ferramenta e o pior caso."""
        v = grounding.verificar("O MTBF da frota e de 257,7 dias.", [])
        assert not v.aterrado


class TestExtracaoDeResultados:
    def test_percorre_estrutura_aninhada(self) -> None:
        numeros = grounding.extrair_numeros_de({"ativos": [{"rul": 47.3, "custo": 1000}, {"rul": 12.0}], "total": 2})
        assert {47.3, 1000.0, 12.0, 2.0} <= numeros

    def test_booleano_nao_vira_numero(self) -> None:
        """True viraria 1.0 e dispensaria um 1 inventado no texto."""
        assert grounding.extrair_numeros_de({"alarme": True, "outro": False}) == set()

    def test_aceita_json_serializado(self) -> None:
        v = grounding.verificar("RUL de 47,3.", ['{"rul_previsto_ciclos": 47.3}'])
        assert v.aterrado


class TestResumo:
    def test_resumo_lista_os_suspeitos(self) -> None:
        v = grounding.verificar("Valores de 999 e 888.", [RESULTADO])
        assert "999" in v.resumo and "888" in v.resumo
