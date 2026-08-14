import logging
import sys


def _force_utf8_console() -> None:
    """Garante stdout/stderr em UTF-8, mesmo no console do Windows.

    Sem isto o console do Windows usa cp1252, e QUALQUER caractere fora dessa
    tabela derruba quem estiver escrevendo. Nao e hipotetico: o cliente do
    MLflow imprime "\\U0001f3c3 View run <nome> at: <url>" ao encerrar um run
    contra um servidor de tracking HTTP, e isso levantava UnicodeEncodeError
    dentro do `__exit__` de `mlflow.start_run()` -- matando o registro do
    modelo depois de todos os modelos ja terem treinado.

    O detalhe que torna o bug traicoeiro: so aparece com servidor HTTP. Com
    backend SQLite o MLflow nao tem URL para imprimir, entao o mesmo codigo
    rodou por toda a Fase 3 sem sintoma e quebrou quando a Fase 4 trocou o
    store por um servidor compartilhado.

    Fica aqui, e nao no ponto de entrada, porque todo modulo do projeto ja
    importa este arquivo -- e a unica forma de a protecao valer tanto para
    `python -m engineering.ml.train` quanto para uma task do Airflow.
    """
    for stream in (sys.stdout, sys.stderr):
        # `reconfigure` so existe em TextIOWrapper; sob pytest ou pipes
        # exoticos o stream pode ser outro objeto, e ai nao ha o que ajustar.
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            # Stream ja fechado ou nao reconfiguravel: nao ha motivo para
            # impedir o programa de rodar por causa de encoding de console.
            pass


_force_utf8_console()


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        )
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
