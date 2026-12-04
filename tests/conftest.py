"""Fixtures de banco: cada execução cria um schema temporário no PostgreSQL configurado
em .streamlit/secrets.toml, aplica as migrações nele e o remove no fim. Os dados reais
(schema public) nunca são tocados. Sem banco acessível, os testes que o usam são pulados.
"""
import tomllib
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def schema_teste():
    try:
        with open(RAIZ / ".streamlit" / "secrets.toml", "rb") as f:
            url = tomllib.load(f)["database"]["url"]
        conn = psycopg.connect(url, autocommit=True, prepare_threshold=None, connect_timeout=10)
    except Exception as erro:
        pytest.skip(f"Banco indisponível: {erro}")
    nome = f"teste_{uuid.uuid4().hex[:10]}"
    try:
        conn.execute(f'CREATE SCHEMA "{nome}"')
        conn.execute(f'SET search_path TO "{nome}"')
        for arquivo in sorted((RAIZ / "migrations").glob("*.sql")):
            conn.execute(arquivo.read_text(encoding="utf-8"))
        yield nome, url
    finally:
        conn.execute(f'DROP SCHEMA IF EXISTS "{nome}" CASCADE')
        conn.close()


@pytest.fixture
def banco(schema_teste, monkeypatch):
    """Aponta kaxa.db.transacao para o schema temporário e começa cada teste sem usuários."""
    nome, url = schema_teste

    @contextmanager
    def transacao():
        with psycopg.connect(url, row_factory=dict_row, prepare_threshold=None) as conn:
            conn.execute(f'SET search_path TO "{nome}"')
            yield conn

    from kaxa import db

    monkeypatch.setattr(db, "transacao", transacao)
    with transacao() as conn:
        conn.execute("TRUNCATE usuario RESTART IDENTITY CASCADE")
    return transacao
