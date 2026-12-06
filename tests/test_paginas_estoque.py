from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth
from kaxa.services import categorias, produtos
from kaxa.services import estoque as svc
from kaxa.services import usuarios as svc_usuarios

RAIZ = Path(__file__).resolve().parent.parent
GESTORES = ["chefe@exemplo.com"]
PAGINAS = ["estoque_saldos.py", "estoque_inventario.py"]


@pytest.fixture
def contas(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe


def abrir(monkeypatch, arquivo, sub, email):
    monkeypatch.setattr(st, "user", {"is_logged_in": True, "sub": sub, "email": email, "name": "X", "email_verified": True})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    return AppTest.from_file(str(RAIZ / "paginas" / arquivo), default_timeout=60).run()


@pytest.mark.parametrize("arquivo", PAGINAS)
def test_url_direta_operador_bloqueado(contas, monkeypatch, arquivo):
    at = abrir(monkeypatch, arquivo, "sub-op", "op@exemplo.com")
    assert not at.exception
    assert at.error and "permissão" in at.error[0].value
    assert not at.dataframe


@pytest.mark.parametrize("arquivo", PAGINAS)
def test_gestor_abre_as_paginas_sem_produtos(contas, monkeypatch, arquivo):
    at = abrir(monkeypatch, arquivo, "sub-chefe", "chefe@exemplo.com")
    assert not at.exception and not at.error


@pytest.mark.parametrize("arquivo", PAGINAS)
def test_gestor_abre_as_paginas_com_movimentos(contas, monkeypatch, arquivo):
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "3.50", 5)
    svc.contar(contas.id, "inicial", {agua["id"]: 3})
    at = abrir(monkeypatch, arquivo, "sub-chefe", "chefe@exemplo.com")
    assert not at.exception and not at.error
    assert at.dataframe or at.get("arrow_data_frame")
