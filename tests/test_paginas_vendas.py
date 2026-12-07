from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth, relogio
from kaxa.services import caixa, categorias, estoque, parceiros, produtos
from kaxa.services import compras as svc_compras
from kaxa.services import usuarios as svc_usuarios
from kaxa.services import vendas as svc

RAIZ = Path(__file__).resolve().parent.parent
GESTORES = ["chefe@exemplo.com"]
OPERADOR = ("sub-op", "op@exemplo.com")
GESTOR = ("sub-chefe", "chefe@exemplo.com")


@pytest.fixture
def contas(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def agua(contas):
    """Água a R$ 8,00 com 10 unidades em estoque."""
    chefe, _ = contas
    cat = categorias.criar(chefe.id, "Bebidas")
    produto = produtos.criar(chefe.id, cat["id"], "7891000100103", "Agua 500 ml", "8.00", 5, "4.00")
    fornecedor = parceiros.criar(chefe.id, "fornecedor", "Distribuidora X")
    compra = svc_compras.criar(chefe.id, fornecedor["id"], relogio.hoje() + timedelta(days=1), None, [(produto["id"], 10, "5.00")])
    svc_compras.receber(chefe.id, compra["id"])
    return produto


def abrir(monkeypatch, conta=OPERADOR):
    sub, email = conta
    monkeypatch.setattr(st, "user", {"is_logged_in": True, "sub": sub, "email": email, "name": "X", "email_verified": True})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    return AppTest.from_file(str(RAIZ / "paginas" / "vendas.py"), default_timeout=60).run()


def botao(at, rotulo):
    return next(b for b in at.button if b.label == rotulo)


def saldo(chefe, produto):
    return next(s["quantidade"] for s in estoque.saldos(chefe.id) if s["id"] == produto["id"])


def montar_carrinho(at, produto, quantidade=2):
    """Busca pelo nome, adiciona e ajusta a quantidade."""
    at.text_input(key="busca_0").set_value("agua").run()
    at.button(key=f"add_{produto['id']}_0").click().run()
    at.number_input(key=f"qtd_{produto['id']}_0").set_value(quantidade).run()
    return at


def test_caixa_fechado_nao_deixa_vender(contas, agua, monkeypatch):
    at = abrir(monkeypatch)
    assert not at.exception
    assert any("caixa está fechado" in w.value for w in at.warning)
    assert not [b.label for b in at.button if b.label == "Finalizar venda"]


def test_venda_em_dinheiro_pela_tela_mostra_troco_e_comprovante(contas, agua, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    at = montar_carrinho(abrir(monkeypatch), agua)
    assert not at.exception and not at.error
    assert next(m.value for m in at.metric if m.label == "Total") == "R$ 16,00"
    assert botao(at, "Finalizar venda").disabled  # falta o valor recebido

    at.number_input(key="recebido_0").set_value(10.0).run()
    assert any("Faltam R$ 6,00" in w.value for w in at.warning) and botao(at, "Finalizar venda").disabled
    at.number_input(key="recebido_0").set_value(20.0).run()
    assert next(m.value for m in at.metric if m.label == "Troco") == "R$ 4,00"
    botao(at, "Finalizar venda").click().run()

    assert not at.exception and not at.error
    assert any("Venda concluída" in s.value for s in at.success)
    assert saldo(chefe, agua) == 8
    assert caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("56.00")
    [venda] = svc.listar(op.id)
    assert venda["total"] == Decimal("16.00") and venda["troco"] == Decimal("4.00")
    texto = " ".join(m.value for m in at.markdown)
    assert "Troco:** R$ 4,00" in texto and "Comprovante operacional, sem valor fiscal" in " ".join(c.value for c in at.caption)
    # o carrinho esvaziou e a próxima venda usa outra chave
    assert "Nova venda" in [b.label for b in at.button]


def test_leitor_de_codigo_de_barras_adiciona_ao_carrinho(contas, agua, monkeypatch):
    _, op = contas
    caixa.abrir(op.id, "40")
    at = abrir(monkeypatch)
    at.text_input(key="busca_0").set_value("7891000100103").run()
    assert not at.exception
    assert at.number_input(key=f"qtd_{agua['id']}_0").value == 1
    assert at.text_input(key="busca_0").value == ""  # busca limpa para o próximo item
    assert next(m.value for m in at.metric if m.label == "Total") == "R$ 8,00"


def test_pix_e_cartao_nao_pedem_valor_recebido_e_ficam_fora_da_gaveta(contas, agua, monkeypatch):
    _, op = contas
    sessao = caixa.abrir(op.id, "40")
    at = montar_carrinho(abrir(monkeypatch), agua, 1)
    at.radio(key="meio_0").set_value("pix").run()
    assert "Valor recebido (R$)" not in [n.label for n in at.number_input]
    assert not botao(at, "Finalizar venda").disabled
    botao(at, "Finalizar venda").click().run()
    assert not at.exception and not at.error
    assert caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("40.00")
    assert svc.listar(op.id)[0]["meio"] == "pix"


def test_estoque_insuficiente_mostra_erro_e_mantem_o_carrinho(contas, agua, monkeypatch):
    chefe, op = contas
    caixa.abrir(op.id, "40")
    at = montar_carrinho(abrir(monkeypatch), agua, 9)
    estoque.contar(chefe.id, "Venda no balcão ao lado", {agua["id"]: 3})  # o saldo caiu depois da busca
    at.radio(key="meio_0").set_value("pix").run()
    botao(at, "Finalizar venda").click().run()
    assert at.error and "Estoque insuficiente" in at.error[0].value
    assert svc.listar(op.id) == [] and saldo(chefe, agua) == 3
    assert at.number_input(key=f"qtd_{agua['id']}_0").value == 9  # carrinho preservado para corrigir


def test_historico_e_cancelamento_pelo_gestor(contas, agua, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    venda = svc.finalizar(op.id, sessao["id"], [(agua["id"], 2)], "dinheiro", svc.nova_chave(), "20")
    at = abrir(monkeypatch, GESTOR)
    assert not at.exception and not at.error
    tabela = at.dataframe[0].value
    assert list(tabela["Venda"]) == [f"#{venda['id']}"] and list(tabela["Pagamento"]) == ["Dinheiro"]

    next(s for s in at.selectbox if s.label == "Ver comprovante").select_index(0).run()
    assert not at.exception
    form = botao(at, "Cancelar venda")
    at.text_input[-1].set_value("Cliente desistiu")
    form.click().run()
    assert at.error and "devolvido ao cliente" in at.error[0].value  # recebida: falta confirmar o reembolso
    assert svc.obter(chefe.id, venda["id"])["status"] == "concluida"

    next(c for c in at.checkbox if "foi devolvido ao cliente" in c.label).check()
    at.text_input[-1].set_value("Cliente desistiu")
    botao(at, "Cancelar venda").click().run()
    assert not at.exception and not at.error
    assert any(f"Venda #{venda['id']} cancelada" in s.value for s in at.success)
    assert svc.obter(chefe.id, venda["id"])["status"] == "cancelada"
    assert saldo(chefe, agua) == 10 and caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("40.00")


def test_operador_ve_o_historico_mas_nao_o_cancelamento(contas, agua, monkeypatch):
    _, op = contas
    sessao = caixa.abrir(op.id, "40")
    svc.finalizar(op.id, sessao["id"], [(agua["id"], 1)], "pix", svc.nova_chave())
    at = abrir(monkeypatch)
    next(s for s in at.selectbox if s.label == "Ver comprovante").select_index(0).run()
    assert not at.exception
    assert "Cancelar venda" not in [b.label for b in at.button]


def test_cancelamento_so_no_turno_da_venda(contas, agua, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    svc.finalizar(op.id, sessao["id"], [(agua["id"], 1)], "pix", svc.nova_chave())
    caixa.fechar(op.id, sessao["id"], "40")
    caixa.abrir(op.id, "0")
    at = abrir(monkeypatch, GESTOR)
    next(s for s in at.selectbox if s.label == "Ver comprovante").select_index(0).run()
    assert any("turno de caixa em que a venda ocorreu" in i.value for i in at.info)
    assert "Cancelar venda" not in [b.label for b in at.button]


def test_pagina_exige_login(contas, monkeypatch):
    monkeypatch.setattr(st, "user", {"is_logged_in": False})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    at = AppTest.from_file(str(RAIZ / "paginas" / "vendas.py"), default_timeout=60).run()
    assert not [b.label for b in at.button if b.label == "Finalizar venda"]
