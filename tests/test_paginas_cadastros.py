from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth
from kaxa.services import categorias, produtos
from kaxa.services import usuarios as svc_usuarios

RAIZ = Path(__file__).resolve().parent.parent
GESTORES = ["chefe@exemplo.com"]
PAGINAS = ["cadastros_produtos.py", "cadastros_categorias.py", "cadastros_fornecedores.py", "cadastros_clientes.py"]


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
    assert not at.text_input and not at.dataframe


@pytest.mark.parametrize("arquivo", PAGINAS)
def test_gestor_abre_as_paginas(contas, monkeypatch, arquivo):
    at = abrir(monkeypatch, arquivo, "sub-chefe", "chefe@exemplo.com")
    assert not at.exception
    assert not at.error


def test_gestor_cria_categoria_pela_tela(contas, monkeypatch):
    at = abrir(monkeypatch, "cadastros_categorias.py", "sub-chefe", "chefe@exemplo.com")
    at.text_input[0].set_value("Bebidas")
    at.button[0].click().run()
    assert not at.exception and not at.error
    assert [c["nome"] for c in categorias.listar(contas.id)] == ["Bebidas"]


def test_tela_mostra_codigo_automatico_bloqueado_e_cadastra_com_ele(contas, monkeypatch):
    cat = categorias.criar(contas.id, "Bebidas")
    produtos.criar(contas.id, cat["id"], None, "Água", "3", 0)  # ocupa o código 1
    at = abrir(monkeypatch, "cadastros_produtos.py", "sub-chefe", "chefe@exemplo.com")
    codigo = [t for t in at.text_input if t.label == "Código (automático)"][0]
    assert codigo.value == "2" and codigo.disabled
    [t for t in at.text_input if t.label == "Nome"][0].set_value("Suco")
    [b for b in at.button if b.label == "Cadastrar"][0].click().run()
    assert not at.exception and not at.error
    assert [p["codigo"] for p in produtos.listar(contas.id)] == ["1", "2"]


def test_tela_mostra_erro_de_codigo_de_barras_duplicado(contas, monkeypatch):
    cat = categorias.criar(contas.id, "Bebidas")
    produtos.criar(contas.id, cat["id"], "789", "Água", "3", 0)
    at = abrir(monkeypatch, "cadastros_produtos.py", "sub-chefe", "chefe@exemplo.com")
    [t for t in at.text_input if t.label == "Código de barras (opcional)"][0].set_value("789")
    [t for t in at.text_input if t.label == "Nome"][0].set_value("Outra água")
    [b for b in at.button if b.label == "Cadastrar"][0].click().run()
    assert any("código de barras" in e.value for e in at.error)
    assert len(produtos.listar(contas.id)) == 1


def test_tela_cadastra_produto_com_custo_e_mostra_margem(contas, monkeypatch):
    cat = categorias.criar(contas.id, "Bebidas")
    produtos.criar(contas.id, cat["id"], None, "Água", "4", 0, "3")
    at = abrir(monkeypatch, "cadastros_produtos.py", "sub-chefe", "chefe@exemplo.com")
    [t for t in at.text_input if t.label == "Nome"][0].set_value("Suco")
    [t for t in at.text_input if t.label == "Custo / preço de compra (R$, opcional)"][0].set_value("2,50")
    [n for n in at.number_input if n.label == "Preço de venda (R$)"][0].set_value(5.0)
    [b for b in at.button if b.label == "Cadastrar"][0].click().run()
    assert not at.exception and not at.error
    suco = [p for p in produtos.listar(contas.id) if p["nome"] == "Suco"][0]
    assert str(suco["custo"]) == "2.50"
    tabela = at.dataframe[0].value
    assert list(tabela["Margem (%)"]) == [25.0, 50.0]  # Água: (4-3)/4; Suco: (5-2,5)/5
