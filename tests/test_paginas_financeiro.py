from datetime import timedelta
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth, relogio
from kaxa.services import categorias, parceiros, produtos
from kaxa.services import compras as svc_compras
from kaxa.services import financeiro as svc
from kaxa.services import usuarios as svc_usuarios

RAIZ = Path(__file__).resolve().parent.parent
GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def contas(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe


def abrir(monkeypatch, sub="sub-chefe", email="chefe@exemplo.com", secao=None):
    monkeypatch.setattr(st, "user", {"is_logged_in": True, "sub": sub, "email": email, "name": "X", "email_verified": True})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    at = AppTest.from_file(str(RAIZ / "paginas" / "financeiro.py"), default_timeout=60)
    if secao:
        at.session_state["fin_secao"] = secao
    return at.run()


def botao(at, rotulo):
    return next(b for b in at.button if b.label == rotulo)


def abertos(at) -> list[int]:
    """Ids dos títulos listados, na ordem da tela (um botão Abrir por linha)."""
    return [int(b.key.removeprefix("abrir_titulo_")) for b in at.button if b.key and b.key.startswith("abrir_titulo_")]


@pytest.fixture
def compra_recebida(contas):
    fornecedor = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    compra = svc_compras.criar(contas.id, fornecedor["id"], relogio.hoje() + timedelta(days=1), None, [(agua["id"], 10, "5.00")])
    svc_compras.receber(contas.id, compra["id"])
    return compra


def test_operador_bloqueado_na_url_direta(contas, monkeypatch):
    at = abrir(monkeypatch, "sub-op", "op@exemplo.com")
    assert not at.exception
    assert at.error and "permissão" in at.error[0].value
    assert not at.dataframe and not at.metric


@pytest.mark.parametrize("secao", ["Painel", "Pendências e baixa", "Fluxo realizado", "Lançamento avulso", "Categorias", "Gaveta"])
def test_gestor_abre_cada_secao_sem_dados(contas, monkeypatch, secao):
    at = abrir(monkeypatch, secao=secao)
    assert not at.exception and not at.error


def test_painel_mostra_total_a_pagar_e_por_fornecedor(compra_recebida, monkeypatch):
    at = abrir(monkeypatch)
    assert not at.exception and not at.error
    valores = {m.label: m.value for m in at.metric}
    assert valores["Total a pagar"] == "R$ 50,00" and valores["Total a receber"] == "R$ 0,00"
    assert [s.value for s in at.subheader] == ["A pagar por fornecedor", "A receber por cliente"]
    assert at.dataframe[0].value["Fornecedor"].tolist() == ["Distribuidora X"]


def test_pendencias_listam_o_titulo_e_a_baixa_aparece_no_fluxo(compra_recebida, contas, monkeypatch):
    at = abrir(monkeypatch, secao="Pendências e baixa")
    assert not at.exception and not at.error
    assert abertos(at) == [svc.listar_titulos(contas.id)[0]["id"]]  # um botão Abrir por título
    svc.quitar(contas.id, svc.listar_titulos(contas.id)[0]["id"])

    at = abrir(monkeypatch, secao="Fluxo realizado")
    assert not at.exception and not at.error
    valores = {m.label: m.value for m in at.metric}
    assert valores["Saídas"] == "R$ 50,00" and valores["Entradas"] == "R$ 0,00"
    assert "50,00" in valores["Saldo do período"]


def test_abrir_titulo_e_dar_baixa_pela_tela(compra_recebida, contas, monkeypatch):
    titulo_id = svc.listar_titulos(contas.id)[0]["id"]
    at = abrir(monkeypatch, secao="Pendências e baixa")
    at.button(key=f"abrir_titulo_{titulo_id}").click().run()
    assert not at.exception and not at.error
    assert any(s.value.startswith(f"Título #{titulo_id}") for s in at.subheader)
    assert not abertos(at)  # o detalhe ocupa o lugar da lista
    at.checkbox(key=f"confirma_baixa_{titulo_id}").check().run()
    at.button(key=f"baixa_{titulo_id}").click().run()
    assert not at.exception and not at.error
    assert svc.obter_titulo(contas.id, titulo_id)["status"] == "liquidado"
    botao(at, "← Voltar para a lista").click().run()
    assert not at.exception and not [s for s in at.subheader if s.value.startswith("Título #")]


def test_lista_de_titulos_longa_mostra_aos_poucos(contas, monkeypatch):
    cat = next(c for c in svc.listar_categorias(contas.id, "pagar") if c["nome"] == "Aluguel")  # categoria de fábrica
    ids = [svc.lancar_avulso(contas.id, "pagar", cat["id"], f"Despesa {n}", "10.00", relogio.hoje() + timedelta(days=5))["id"] for n in range(23)]
    at = abrir(monkeypatch, secao="Pendências e baixa")
    assert len(abertos(at)) == 20
    botao(at, "Mostrar mais (3 restantes)").click().run()
    assert sorted(abertos(at)) == sorted(ids)


def test_lancar_despesa_avulsa_pela_tela(contas, monkeypatch):
    at = abrir(monkeypatch, secao="Lançamento avulso")
    assert not at.exception and not at.error
    at.text_input[0].set_value("Aluguel de dezembro")
    at.number_input[0].set_value(1200.0)
    next(b for b in at.button if b.label == "Lançar").click().run()
    assert not at.exception and not at.error
    [titulo] = svc.listar_titulos(contas.id)
    assert titulo["descricao"] == "Aluguel de dezembro" and str(titulo["valor"]) == "1200.00" and titulo["status"] == "aberto"


def test_lancamento_avulso_invalido_mostra_erro(contas, monkeypatch):
    at = abrir(monkeypatch, secao="Lançamento avulso")
    next(b for b in at.button if b.label == "Lançar").click().run()
    assert any("descrição" in e.value.lower() for e in at.error)
    assert svc.listar_titulos(contas.id) == []


def test_criar_categoria_pela_tela(contas, monkeypatch):
    at = abrir(monkeypatch, secao="Categorias")
    at.text_input[0].set_value("Reforma da loja")
    next(b for b in at.button if b.label == "Criar categoria").click().run()
    assert not at.exception and not at.error
    assert "Reforma da loja" in [c["nome"] for c in svc.listar_categorias(contas.id, "pagar")]
