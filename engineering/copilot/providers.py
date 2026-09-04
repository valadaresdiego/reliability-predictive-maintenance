"""De onde vem o modelo: Ollama local ou Groq (camada gratuita).

Os dois expoem a MESMA interface -- `/v1/chat/completions` no formato OpenAI,
com tool calling -- entao o copiloto fala com um cliente so e o que muda e a
`base_url`. Nao ha `if provedor == ...` espalhado pelo agente: a escolha acontece
uma vez, aqui, e vira um objeto.

## Por que estes dois, e por que a Groq vem primeiro

Ollama roda o modelo na maquina: sem chave, sem custo por token, sem dado da
frota saindo da rede. Groq roda modelo aberto em nuvem com camada gratuita, e
serve tambem para quem clona o repositorio e nao quer baixar 9 GB de peso.

A ordem de deteccao ja foi a inversa. Mudou por medida, nao por gosto: a
avaliacao de 20 perguntas (`docs/eval-copiloto.json`) mostrou o `qwen2.5:14b`
quebrando POR COMPLETO em 3 delas -- respondendo em tailandes, sem chamar
ferramenta nenhuma -- alem de ficar atras nas tres metricas:

    ferramenta certa    80%  ->  100%
    respostas aterradas 60%  ->   90%
    atribuicao certa    70%  ->   85%

Quinze por cento de falha catastrofica e caro demais para ser o padrao. O local
continua disponivel e selecionavel na pagina: quando o dado nao pode sair da
rede, essa restricao vence a qualidade, e quem olha a tela e quem sabe disso.

`COPILOT_PROVEDOR=ollama` forca o local.

## A armadilha: modelo sem tool calling

Um modelo que nao suporta ferramentas nao devolve erro quando recebe `tools` --
ele **ignora o parametro e responde de cabeca**, que e exatamente o pior
resultado possivel aqui: texto fluente, numero inventado, nenhuma chamada. Por
isso `_modelo_ollama_com_ferramentas` le as capacidades em `/api/tags` e so
escolhe automaticamente um modelo que declare `tools`.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

OLLAMA_URL_PADRAO = "http://localhost:11434"
GROQ_URL = "https://api.groq.com/openai/v1"

# Camada gratuita da Groq, com tool calling. Apesar do prefixo, `gpt-oss` e
# modelo ABERTO (peso liberado) rodando na infra da Groq -- nenhuma chamada vai
# para a OpenAI.
#
# O catalogo da Groq MUDA: o padrao anterior aqui (llama-3.3-70b-versatile) foi
# aposentado e passou a devolver 404. Por isso `modelos_disponiveis` existe: em
# vez de adivinhar de novo, a mensagem de erro lista o que a conta enxerga.
GROQ_MODELO_PADRAO = "openai/gpt-oss-120b"

# Modelo local pequeno leva dezenas de segundos por turno em CPU, e o loop tem
# varios turnos. O timeout do cliente OpenAI e por requisicao, nao por loop.
TIMEOUT_OLLAMA = 300.0
TIMEOUT_GROQ = 60.0


@dataclass(frozen=True)
class Provedor:
    """Um endpoint compativel com OpenAI, ja resolvido para uso."""

    nome: str
    base_url: str
    api_key: str
    modelo: str
    timeout: float

    @property
    def local(self) -> bool:
        return self.nome == "ollama"

    def descricao(self) -> str:
        onde = "local" if self.local else "nuvem"
        return f"{self.nome} ({onde}): {self.modelo}"


class ProvedorIndisponivel(RuntimeError):
    """Nem Ollama responde, nem ha chave da Groq."""


def _base_ollama() -> str:
    return os.environ.get("OLLAMA_HOST", OLLAMA_URL_PADRAO).rstrip("/")


def _tags_do_ollama(timeout: float = 2.0) -> list[dict[str, Any]] | None:
    """Modelos instalados no Ollama local, ou None se o servidor nao responde.

    Timeout curto de proposito: isto roda na deteccao, e o custo de esperar por
    um servidor que nao existe recai sobre quem so quer usar a Groq.
    """
    try:
        with urllib.request.urlopen(f"{_base_ollama()}/api/tags", timeout=timeout) as resposta:
            return json.loads(resposta.read()).get("models", [])
    except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError):
        return None


def _modelo_ollama_com_ferramentas(modelos: list[dict[str, Any]]) -> str | None:
    """Primeiro modelo instalado que declara a capacidade `tools`.

    Modelo sem `tools` ignora o parametro e responde de cabeca -- o modo de
    falha mais perigoso deste projeto, porque parece sucesso.
    """
    for modelo in modelos:
        if "tools" in (modelo.get("capabilities") or []):
            return modelo.get("name")
    return None


def ollama(modelo: str | None = None) -> Provedor | None:
    """Provedor Ollama local, ou None se o servidor nao responde.

    O `api_key` e um placeholder: o Ollama nao autentica, mas o cliente OpenAI
    exige que o campo exista.
    """
    modelos = _tags_do_ollama()
    if modelos is None:
        return None

    escolhido = modelo or os.environ.get("OLLAMA_MODELO") or _modelo_ollama_com_ferramentas(modelos)
    if not escolhido:
        return None

    return Provedor(
        nome="ollama",
        base_url=f"{_base_ollama()}/v1",
        api_key="ollama",
        modelo=escolhido,
        timeout=TIMEOUT_OLLAMA,
    )


def _chave_da_groq() -> str:
    """A chave, do ambiente ou do `.env` do projeto.

    O import de `config` e por efeito colateral: e ele quem chama `load_dotenv`.
    Sem isto a chave so funcionaria por acidente -- quando algum outro modulo do
    caminho tivesse importado `config` antes. Com isto ela pode morar no `.env`
    junto do DATABASE_URL, que e onde o usuario ja guarda segredo, em vez de
    exigir um `export` a cada sessao de terminal.
    """
    import engineering.common.config  # noqa: F401  (efeito colateral: load_dotenv)

    return os.environ.get("GROQ_API_KEY", "")


def groq(modelo: str | None = None) -> Provedor | None:
    """Provedor Groq, ou None se `GROQ_API_KEY` nao esta no ambiente nem no `.env`."""
    chave = _chave_da_groq()
    if not chave:
        return None
    return Provedor(
        nome="groq",
        base_url=GROQ_URL,
        api_key=chave,
        modelo=modelo or os.environ.get("GROQ_MODELO") or GROQ_MODELO_PADRAO,
        timeout=TIMEOUT_GROQ,
    )


def detectar() -> Provedor:
    """Escolhe o provedor disponivel. Groq primeiro; Ollama como alternativa.

    A ordem vem da avaliacao, nao de preferencia: o modelo local falha por
    completo em 15% das perguntas (ver o docstring do modulo).

    `COPILOT_PROVEDOR=ollama|groq` forca a escolha e faz a indisponibilidade
    virar erro em vez de silenciosamente cair no outro -- que e o que se quer em
    teste e em demonstracao.
    """
    forcado = (os.environ.get("COPILOT_PROVEDOR") or "").strip().lower()
    if forcado == "ollama":
        if (p := ollama()) is None:
            raise ProvedorIndisponivel(
                f"COPILOT_PROVEDOR=ollama, mas nenhum modelo com tool calling em {_base_ollama()}. "
                "Rode `ollama serve` e `ollama pull qwen2.5:14b`."
            )
        return p
    if forcado == "groq":
        if (p := groq()) is None:
            raise ProvedorIndisponivel("COPILOT_PROVEDOR=groq, mas GROQ_API_KEY nao esta definida.")
        return p
    if forcado:
        raise ProvedorIndisponivel(f"COPILOT_PROVEDOR={forcado!r} nao e reconhecido. Use 'ollama' ou 'groq'.")

    for tentativa in (groq, ollama):
        if (p := tentativa()) is not None:
            return p

    raise ProvedorIndisponivel(
        "Nenhum provedor disponivel. Defina GROQ_API_KEY no `.env` (chave gratuita "
        "em https://console.groq.com/keys) ou suba o Ollama com um modelo que "
        "suporte ferramentas (`ollama pull qwen2.5:14b`)."
    )


def disponivel() -> Provedor | None:
    """Como `detectar`, mas devolve None em vez de levantar. Para a UI."""
    try:
        return detectar()
    except ProvedorIndisponivel:
        return None


def disponiveis() -> list[Provedor]:
    """TODOS os provedores utilizaveis agora, na ordem de preferencia.

    `detectar` responde "qual usar"; esta responde "quais existem", que e o que
    uma interface precisa para oferecer a escolha. A diferenca importa porque a
    troca nao e cosmetica: local custa ~1 min por pergunta, erra mais e nao
    manda dado para fora; a Groq responde em segundos, acerta mais e manda. Quem
    esta olhando a tela e quem deveria decidir isso, nao a ordem de um `for`.

    Mesma ordem de `detectar`: o primeiro da lista e o padrao da interface.
    """
    return [p for p in (groq(), ollama()) if p is not None]


def criar_cliente(provedor: Provedor):
    """Cliente OpenAI apontado para o provedor. Importa `openai` so aqui."""
    from openai import OpenAI

    return OpenAI(base_url=provedor.base_url, api_key=provedor.api_key, timeout=provedor.timeout)


def modelos_disponiveis(provedor: Provedor) -> list[str]:
    """Modelos que a conta enxerga, perguntando ao proprio provedor.

    Serve para a mensagem de erro quando o modelo configurado nao existe. O
    catalogo da Groq muda -- o padrao anterior deste modulo foi aposentado e
    passou a devolver 404 --, entao a alternativa a isto seria adivinhar de novo
    a cada mudanca, e mandar o usuario adivinhar junto.

    Devolve lista vazia se a consulta falhar: isto roda dentro de um caminho de
    erro, e falhar ali nao pode substituir o erro original por outro.
    """
    try:
        return sorted(m.id for m in criar_cliente(provedor).models.list().data)
    except Exception:  # noqa: BLE001 - melhor sem a lista do que sem o erro real
        return []
