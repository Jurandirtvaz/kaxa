"""Acesso ao PostgreSQL.

Regra do projeto: toda operação que altera dados roda dentro de `transacao()`.
Se qualquer passo lançar exceção, o PostgreSQL desfaz tudo (rollback).
"""
from contextlib import contextmanager

import psycopg
import streamlit as st
from psycopg.rows import dict_row

def _url() -> str:
    return st.secrets["database"]["url"]

@contextmanager
def transacao():
    """Abre conexão + transação. Commit ao sair sem erro; rollback se der exceção."""
    # prepare_threshold=None evita erro com o pooler do Supabase
    with psycopg.connect(_url(), row_factory=dict_row, prepare_threshold=None) as conn:
        yield conn

def consultar(sql: str, params=None) -> list[dict]:
    """Executa um SELECT e devolve a lista de dicionários"""
    with transacao() as conn:
        return conn.execute(sql, params).fetchall()

def consultar_um(sql: str, params=None) -> dict | None:
    """Executa um SELECT e devolve a primeira linha (ou None)"""
    with transacao() as conn:
        return conn.execute(sql, params).fetchone()