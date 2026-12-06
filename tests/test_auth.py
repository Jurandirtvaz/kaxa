from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth

RAIZ = Path(__file__).resolve().parent.parent


def _usuario(monkeypatch, dados):
    monkeypatch.setattr(st, "user", dados)


def test_visitante_sem_identidade(monkeypatch):
    _usuario(monkeypatch, {"is_logged_in": False})
    assert auth.identidade() is None


def test_conta_google_valida(monkeypatch):
    _usuario(monkeypatch, {
        "is_logged_in": True, "sub": "123", "email": "Ana@Exemplo.com",
        "name": "Ana", "email_verified": True,
    })
    ident = auth.identidade()
    assert ident.sub == "123"
    assert ident.email == "ana@exemplo.com"
    assert ident.nome == "Ana"


def test_email_nao_verificado_ou_sem_sub_vira_visitante(monkeypatch):
    _usuario(monkeypatch, {"is_logged_in": True, "sub": "1", "email": "a@b.c", "email_verified": False})
    assert auth.identidade() is None
    _usuario(monkeypatch, {"is_logged_in": True, "email": "a@b.c"})
    assert auth.identidade() is None


def test_visitante_ve_entrada_e_pagina_interna_bloqueada():
    # Acesso direto a página interna sem login: mostra só a entrada.
    at = AppTest.from_file(str(RAIZ / "paginas" / "identificacao.py")).run()
    assert not at.exception
    assert [b.label for b in at.button] == ["Entrar com Google"]
    assert not at.subheader
