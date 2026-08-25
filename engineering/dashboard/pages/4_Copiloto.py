"""Pagina 4: Copiloto de manutencao.

Pergunta em linguagem natural sobre a frota, respondida com ferramentas sobre os
mesmos marts que as outras paginas leem.

O que distingue esta pagina de um chat qualquer e o que aparece ABAIXO da
resposta: o rastro das ferramentas chamadas e o veredito de aterramento. Sem
isso o usuario precisa confiar; com isso ele pode conferir.
"""

from __future__ import annotations

import sys
from pathlib import Path

_RAIZ = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

import streamlit as st  # noqa: E402

from engineering.copilot import agent, providers  # noqa: E402
from engineering.dashboard.ui import configurar_pagina  # noqa: E402

configurar_pagina("Copiloto")

CHAVE_HISTORICO = "copiloto_historico"

EXEMPLOS = [
    "Quais os 5 primeiros da fila e por que estao la?",
    "Como esta o ativo EQ-TRN-0048?",
    "Compare a planta BR02 com a frota inteira",
    "Qual ativo de alta criticidade tem o pior MTBF?",
]


def _render_resposta(resposta: agent.Resposta) -> None:
    st.markdown(resposta.texto or "_(sem texto na resposta)_")

    veredito = resposta.veredito
    if veredito is None:
        return

    if veredito.aterrado:
        st.caption(f":material/verified: {veredito.resumo}")
    else:
        st.warning(
            f"**Numeros sem origem em ferramenta.** {veredito.resumo}\n\n"
            "Isso significa que o modelo escreveu um valor que nao esta em nenhum "
            "resultado consultado. Trate a resposta como nao confiavel."
        )
        for suspeito in veredito.suspeitos:
            st.caption(f"`{suspeito.texto}` em: ...{suspeito.contexto}...")

    with st.expander(f"Ferramentas chamadas ({len(resposta.chamadas)})"):
        st.markdown(agent.formatar_rastro(resposta))
        st.caption(
            "O modelo nao calcula nada: ele escolhe a ferramenta, le o resultado e "
            "escreve a explicacao. Toda consulta le os mesmos marts do dbt que as "
            f"outras paginas. Respondido por `{resposta.modelo}` via {resposta.provedor}."
        )


def _escolher_provedor(opcoes: list[providers.Provedor]) -> providers.Provedor:
    """Deixa o usuario escolher o modelo quando ha mais de um.

    A troca nao e cosmetica, e por isso ela fica na tela em vez de numa variavel
    de ambiente: o modelo local nao manda dado de operacao para fora e leva ~1
    minuto por pergunta; a Groq responde em segundos e manda. Quem esta olhando
    o painel e quem tem contexto para decidir.
    """
    if len(opcoes) == 1:
        unico = opcoes[0]
        st.caption(f":material/memory: Modelo: **{unico.modelo}** ({unico.nome})")
        return unico

    rotulos = {f"{p.modelo} -- {'local, mais lento' if p.local else 'nuvem, rapido'}": p for p in opcoes}
    escolhido = st.selectbox(
        "Modelo",
        list(rotulos),
        key="copiloto_provedor",
        help=(
            "Local (Ollama): nenhum dado da frota sai da rede, ~1 min por pergunta. "
            "Nuvem (Groq): responde em segundos, e a pergunta e os resultados das "
            "ferramentas trafegam para o provedor."
        ),
    )
    return rotulos[escolhido]


def _ajudar_com_modelo_inexistente(erro: Exception, provedor: providers.Provedor) -> None:
    """Transforma o 404 de modelo aposentado em instrucao acionavel.

    O catalogo da Groq muda, e "model_not_found" sozinho manda o usuario
    procurar na documentacao qual nome usar hoje. O provedor sabe a resposta --
    basta perguntar.
    """
    if "model_not_found" not in str(erro) and "does not exist" not in str(erro):
        return

    modelos = providers.modelos_disponiveis(provedor)
    if not modelos:
        return

    st.info(
        f"O modelo `{provedor.modelo}` nao existe mais nesta conta. Defina "
        f"`{'OLLAMA_MODELO' if provedor.local else 'GROQ_MODELO'}` no `.env` com "
        "um dos disponiveis:\n\n" + "\n".join(f"- `{m}`" for m in modelos)
    )


def main() -> None:
    st.title("Copiloto de Manutencao")
    st.caption(
        "Pergunte sobre a frota em linguagem natural. Todo numero da resposta vem "
        "de uma consulta aos marts -- e isso e verificado automaticamente, nao "
        "prometido."
    )

    opcoes = providers.disponiveis()
    if not opcoes:
        st.error(
            "**Nenhum modelo disponivel.** O copiloto roda com modelo aberto, local "
            "ou na camada gratuita da Groq:\n\n"
            "- **Local:** instale o [Ollama](https://ollama.com), rode "
            "`ollama pull qwen2.5:14b` e recarregue. Precisa ser um modelo com "
            "suporte a ferramentas -- sem isso ele ignora as consultas e responde "
            "de cabeca.\n"
            "- **Nuvem:** ponha `GROQ_API_KEY=...` no `.env` do projeto "
            "(chave gratuita em [console.groq.com](https://console.groq.com/keys)).\n\n"
            "As ferramentas e a verificacao de aterramento funcionam sem modelo "
            "nenhum e sao cobertas por testes; o que falta e so a geracao do texto."
        )
        st.stop()

    provedor = _escolher_provedor(opcoes)

    historico = st.session_state.setdefault(CHAVE_HISTORICO, [])

    for turno in historico:
        with st.chat_message(turno["papel"]):
            if turno["papel"] == "user":
                st.markdown(turno["texto"])
            else:
                _render_resposta(turno["resposta"])

    if not historico:
        st.markdown("**Para comecar:**")
        for exemplo in EXEMPLOS:
            st.markdown(f"- {exemplo}")

    pergunta = st.chat_input("O que voce quer saber sobre a frota?")
    if not pergunta:
        return

    historico.append({"papel": "user", "texto": pergunta})
    with st.chat_message("user"):
        st.markdown(pergunta)

    espera = "Consultando os marts... (modelo local leva ~1 min por pergunta)" if provedor.local else "Consultando..."
    with st.chat_message("assistant"), st.spinner(espera):
        try:
            # Historico so com os turnos de texto: os blocos de ferramenta ficam
            # dentro do runner de cada chamada.
            anteriores = [
                {"role": t["papel"], "content": t["texto"] if t["papel"] == "user" else t["resposta"].texto}
                for t in historico[:-1]
            ]
            resposta = agent.responder(pergunta, historico=anteriores, provedor=provedor)
        except Exception as erro:  # noqa: BLE001 - a mensagem tem que chegar ao usuario
            st.error(f"A consulta falhou: {erro}")
            _ajudar_com_modelo_inexistente(erro, provedor)
            historico.pop()
            return

        _render_resposta(resposta)

    historico.append({"papel": "assistant", "resposta": resposta})


main()
