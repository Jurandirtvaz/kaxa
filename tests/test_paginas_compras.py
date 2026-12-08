from decimal import Decimal
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth
from kaxa.services import categorias, parceiros, produtos
from kaxa.services import compras as svc
from kaxa.services import usuarios as svc_usuarios
from tests.test_compras import amanha

RAIZ = Path(__file__).resolve().parent.parent
GESTORES = ["chefe@exemplo.com"]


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


@pytest.fixture
def compra_recebida(contas):
    fornecedor = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    compra = svc.criar(contas.id, fornecedor["id"], amanha(), None, [(agua["id"], 10, "5.00")])
    svc.receber(contas.id, compra["id"])
    return compra


def botao(at, rotulo):
    return next(b for b in at.button if b.label == rotulo)


def abertas(at) -> list[int]:
    """Ids das compras listadas, na ordem da tela (um botão Abrir por linha)."""
    return [int(b.key.removeprefix("abrir_compra_")) for b in at.button if b.key and b.key.startswith("abrir_compra_")]


def textos(at):
    return " ".join([*(m.value for m in at.markdown), *(c.value for c in at.caption)])


def abrir_gestor(monkeypatch, detalhe=None):
    """Abre a página como gestor; `detalhe` simula o clique em Abrir (guarda a compra escolhida)."""
    monkeypatch.setattr(st, "user", {"is_logged_in": True, "sub": "sub-chefe", "email": "chefe@exemplo.com", "name": "X", "email_verified": True})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    at = AppTest.from_file(str(RAIZ / "paginas" / "compras.py"), default_timeout=60)
    if detalhe is not None:
        at.session_state["compra_aberta"] = detalhe
    return at.run()


def test_url_direta_operador_bloqueado(contas, monkeypatch):
    at = abrir(monkeypatch, "compras.py", "sub-op", "op@exemplo.com")
    assert not at.exception
    assert at.error and "permissão" in at.error[0].value
    assert not at.dataframe


def test_pagina_por_fornecedor_nao_existe_mais():
    assert not (RAIZ / "paginas" / "compras_fornecedores.py").exists()
    assert "compras_fornecedores" not in (RAIZ / "app.py").read_text(encoding="utf-8")


def test_gestor_abre_a_pagina_vazia(contas, monkeypatch):
    at = abrir_gestor(monkeypatch)
    assert not at.exception and not at.error
    assert [s.value for s in at.subheader] == ["Nova compra", "Compras registradas"]  # registradas no fim
    assert any("Cadastre um fornecedor ativo" in w.value for w in at.warning)
    assert not [b for b in at.button if b.label == "Abrir compra"]


def test_gestor_abre_a_pagina_com_compra_recebida(compra_recebida, monkeypatch):
    at = abrir_gestor(monkeypatch)
    assert not at.exception and not at.error
    assert abertas(at) == [compra_recebida["id"]]  # a lista mostra só o resumo, com um botão Abrir por compra
    assert not at.dataframe
    assert [s.value for s in at.subheader] == ["Nova compra", "Compras registradas"]


def test_abrir_compra_com_itens_pela_tela(contas, monkeypatch):
    fornecedor = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    suco = produtos.criar(contas.id, cat["id"], None, "Suco", "6.00", 2)
    at = abrir_gestor(monkeypatch)
    assert botao(at, "Abrir compra").disabled  # sem itens não abre

    at.number_input(key="nc_qtd").set_value(10)
    at.number_input(key=f"nc_custo_{agua['id']}").set_value(5.0)
    botao(at, "Adicionar item").click().run()
    assert not at.exception and not at.error
    assert not botao(at, "Abrir compra").disabled
    assert "R$ 50,00" in textos(at)  # total provisório

    at.selectbox(key="nc_produto").set_value(suco["id"]).run()
    at.number_input(key="nc_qtd").set_value(4)
    at.number_input(key=f"nc_custo_{suco['id']}").set_value(2.5)
    botao(at, "Adicionar item").click().run()
    assert "R$ 60,00" in textos(at)

    at.selectbox(key="nc_produto").set_value(agua["id"]).run()  # mesmo produto: substitui
    at.number_input(key="nc_qtd").set_value(2)
    at.number_input(key=f"nc_custo_{agua['id']}").set_value(6.0)
    botao(at, "Adicionar item").click().run()
    assert any("já está na compra" in i.value and "substituídos" in i.value for i in at.info)
    assert "R$ 22,00" in textos(at)

    assert svc.listar(contas.id) == []  # nada gravado até confirmar
    botao(at, "Abrir compra").click().run()
    assert not at.exception and not at.error
    [compra] = svc.listar(contas.id, fornecedor["id"])
    assert (compra["status"], compra["qtd_itens"]) == ("aberta", 2)
    detalhe = svc.obter(contas.id, compra["id"])
    assert [(i["produto_nome"], i["quantidade"], i["custo_unitario"]) for i in detalhe["itens"]] == [
        ("Agua", 2, Decimal("6.00")), ("Suco", 4, Decimal("2.50")),
    ]
    assert any(f"Compra #{compra['id']} aberta" in m.value for m in at.success)
    assert botao(at, "Abrir compra").disabled  # formulário e lista provisória limpos


def test_item_removido_da_lista_provisoria_nao_entra_na_compra(contas, monkeypatch):
    parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    at = abrir_gestor(monkeypatch)
    botao(at, "Adicionar item").click().run()
    assert not botao(at, "Abrir compra").disabled
    botao(at, "Remover item").click().run()
    assert botao(at, "Abrir compra").disabled
    assert svc.listar(contas.id) == []


def test_lista_filtra_por_fornecedor_e_situacao(contas, monkeypatch):
    a = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    b = parceiros.criar(contas.id, "fornecedor", "Atacado Y")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    de_a = svc.criar(contas.id, a["id"], amanha(), None, [(agua["id"], 1, "5")])
    de_b = svc.criar(contas.id, b["id"], amanha(), None, [(agua["id"], 1, "5")])
    svc.receber(contas.id, de_b["id"])

    at = abrir_gestor(monkeypatch)
    assert abertas(at) == [de_b["id"], de_a["id"]]  # mais recente primeiro
    at.selectbox(key="filtro_forn").set_value(a["id"]).run()
    assert abertas(at) == [de_a["id"]]
    at.selectbox(key="filtro_forn").set_value(None).run()
    at.selectbox(key="filtro_status").set_value("recebida").run()
    assert abertas(at) == [de_b["id"]]
    at.selectbox(key="filtro_status").set_value("cancelada").run()
    assert not abertas(at) and any("Nenhuma compra" in i.value for i in at.info)


def test_botao_abrir_leva_ao_detalhe_da_compra(compra_recebida, monkeypatch):
    at = abrir_gestor(monkeypatch)
    at.button(key=f"abrir_compra_{compra_recebida['id']}").click().run()
    assert not at.exception and not at.error
    assert [s.value for s in at.subheader] == [f"Compra #{compra_recebida['id']}"]


def test_lista_longa_mostra_aos_poucos(contas, monkeypatch):
    fornecedor = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    ids = [svc.criar(contas.id, fornecedor["id"], amanha(), None, [(agua["id"], 1, "5")])["id"] for _ in range(23)]
    at = abrir_gestor(monkeypatch)
    assert len(abertas(at)) == 20
    botao(at, "Mostrar mais (3 restantes)").click().run()
    assert sorted(abertas(at)) == sorted(ids)


def test_detalhe_abre_em_tela_propria_e_volta_para_a_lista(compra_recebida, monkeypatch):
    at = abrir_gestor(monkeypatch, detalhe=compra_recebida["id"])
    assert not at.exception and not at.error
    assert [s.value for s in at.subheader] == [f"Compra #{compra_recebida['id']}"]  # sem a lista embaixo
    assert at.dataframe[0].value["Produto"].tolist() == ["Agua"]
    botao(at, "← Voltar para a lista").click().run()
    assert [s.value for s in at.subheader] == ["Nova compra", "Compras registradas"]


def test_detalhe_de_compra_aberta_recebe_e_vira_somente_leitura(contas, monkeypatch):
    fornecedor = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    compra = svc.criar(contas.id, fornecedor["id"], amanha(), None, [(agua["id"], 10, "5.00")])

    at = abrir_gestor(monkeypatch, detalhe=compra["id"])
    assert not at.exception and not at.error
    assert botao(at, "Receber").disabled and botao(at, "Cancelar compra").disabled  # exigem confirmação
    assert botao(at, "Remover item").disabled  # último item
    at.checkbox(key=f"confirma_receber_{compra['id']}").check().run()
    botao(at, "Receber").click().run()
    assert not at.exception and not at.error
    assert svc.obter(contas.id, compra["id"])["status"] == "recebida"

    labels = [b.label for b in at.button]
    assert not {"Receber", "Cancelar compra", "Remover item", "Salvar item"} & set(labels)  # somente leitura
    assert not at.checkbox


def test_detalhe_cancela_o_pedido_aberto(contas, monkeypatch):
    fornecedor = parceiros.criar(contas.id, "fornecedor", "Distribuidora X")
    cat = categorias.criar(contas.id, "Bebidas")
    agua = produtos.criar(contas.id, cat["id"], None, "Agua", "8.00", 5, "4.00")
    compra = svc.criar(contas.id, fornecedor["id"], amanha(), None, [(agua["id"], 10, "5.00")])

    at = abrir_gestor(monkeypatch, detalhe=compra["id"])
    at.checkbox(key=f"confirma_cancelar_{compra['id']}").check().run()
    botao(at, "Cancelar compra").click().run()
    assert not at.exception and not at.error
    assert svc.obter(contas.id, compra["id"])["status"] == "cancelada"
    assert not {"Receber", "Cancelar compra", "Remover item"} & {b.label for b in at.button}
    assert not at.checkbox
