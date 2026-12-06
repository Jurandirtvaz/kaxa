"""Traduz violações de restrição do PostgreSQL em mensagens para o usuário."""
from contextlib import contextmanager

import psycopg

from kaxa.erros import RegraDeNegocio


@contextmanager
def traduzir(duplicados: dict[str, str], vinculo: str | None = None):
    """Converte UniqueViolation (por nome da restrição) e ForeignKeyViolation em RegraDeNegocio.

    `duplicados` mapeia nome da restrição → mensagem. `vinculo` é a mensagem para registro com histórico.
    """
    try:
        yield
    except psycopg.errors.UniqueViolation as erro:
        mensagem = duplicados.get(erro.diag.constraint_name or "")
        if mensagem is None:
            raise
        raise RegraDeNegocio(mensagem) from None
    except psycopg.errors.ForeignKeyViolation:
        if vinculo is None:
            raise
        raise RegraDeNegocio(vinculo) from None
