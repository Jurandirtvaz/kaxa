from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth, relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import caixa, categorias, estoque, parceiros, produtos
from kaxa.services import compras as svc_compras
from kaxa.services import usuarios as svc_usuarios
from kaxa.services import pedidos as svc_pedidos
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
    [venda] = svc.listar(chefe.id)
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
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    at = montar_carrinho(abrir(monkeypatch), agua, 1)
    at.radio(key="meio_0").set_value("pix").run()
    assert "Valor recebido (R$)" not in [n.label for n in at.number_input]
    assert not botao(at, "Finalizar venda").disabled
    botao(at, "Finalizar venda").click().run()
    assert not at.exception and not at.error
    assert caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("40.00")
    assert svc.listar(chefe.id)[0]["meio"] == "pix"


def test_estoque_insuficiente_mostra_erro_e_mantem_o_carrinho(contas, agua, monkeypatch):
    chefe, op = contas
    caixa.abrir(op.id, "40")
    at = montar_carrinho(abrir(monkeypatch), agua, 9)
    estoque.contar(chefe.id, "Venda no balcão ao lado", {agua["id"]: 3})  # o saldo caiu depois da busca
    at.radio(key="meio_0").set_value("pix").run()
    botao(at, "Finalizar venda").click().run()
    assert at.error and "Estoque insuficiente" in at.error[0].value
    assert svc.listar(chefe.id) == [] and saldo(chefe, agua) == 3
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
    next(t for t in at.text_input if t.label == "Motivo (obrigatório)").set_value("Cliente desistiu")
    form.click().run()
    assert at.error and "devolvido ao cliente" in at.error[0].value  # recebida: falta confirmar o reembolso
    assert svc.obter(chefe.id, venda["id"])["status"] == "concluida"

    next(c for c in at.checkbox if "foi devolvido ao cliente" in c.label).check()
    next(t for t in at.text_input if t.label == "Motivo (obrigatório)").set_value("Cliente desistiu")
    botao(at, "Cancelar venda").click().run()
    assert not at.exception and not at.error
    assert any(f"Venda #{venda['id']} cancelada" in s.value for s in at.success)
    assert svc.obter(chefe.id, venda["id"])["status"] == "cancelada"
    assert saldo(chefe, agua) == 10 and caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("40.00")


def test_operador_ve_no_historico_so_as_proprias_vendas(contas, agua, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    minha = svc.finalizar(op.id, sessao["id"], [(agua["id"], 1)], "pix", svc.nova_chave())
    do_gestor = svc.finalizar(chefe.id, sessao["id"], [(agua["id"], 2)], "pix", svc.nova_chave())
    at = abrir(monkeypatch)
    assert not at.exception and not at.error
    assert [t.label for t in at.tabs] == ["Vender", "Histórico", "Orçamentos e pedidos"]
    assert any("só as vendas que você fez" in c.value for c in at.caption)
    assert [f"#{v['id']}" for v in [minha]] == list(at.dataframe[0].value["Venda"])  # a venda do gestor não aparece
    opcoes = next(s for s in at.selectbox if s.label == "Ver comprovante").options
    assert len(opcoes) == 1 and f"#{minha['id']}" in opcoes[0] and f"#{do_gestor['id']}" not in opcoes[0]
    assert "Cancelar venda" not in [b.label for b in at.button]  # cancelar continua só do gestor
    assert [v["id"] for v in svc.listar(op.id)] == [minha["id"]]
    assert {v["id"] for v in svc.listar(chefe.id)} == {minha["id"], do_gestor["id"]}


def test_operador_so_abre_o_comprovante_das_proprias_vendas(contas, agua):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    minha = svc.finalizar(op.id, sessao["id"], [(agua["id"], 1)], "pix", svc.nova_chave())
    do_gestor = svc.finalizar(chefe.id, sessao["id"], [(agua["id"], 1)], "pix", svc.nova_chave())
    assert svc.obter(op.id, minha["id"])["id"] == minha["id"]
    with pytest.raises(AcessoNegado):
        svc.obter(op.id, do_gestor["id"])
    assert svc.obter(chefe.id, minha["id"])["id"] == minha["id"]  # o gestor abre qualquer uma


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


# ---- aba Orçamentos e pedidos

def contagens(banco):
    with banco() as conn:
        return {
            t: conn.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
            for t in ("estoque_movimento", "caixa_movimento", "titulo", "titulo_baixa", "venda")
        }


def criar_pela_tela(at, produto, quantidade=2, tipo="pedido"):
    at.text_input(key="ped_busca_0").set_value("agua").run()
    at.button(key=f"ped_add_{produto['id']}_0").click().run()
    at.number_input(key=f"ped_qtd_{produto['id']}_0").set_value(quantidade).run()
    at.radio(key="ped_tipo_0").set_value(tipo).run()
    at.button(key="ped_criar_0").click().run()
    return at


def abrir_documento(at, indice=0):
    at.selectbox(key="ped_escolhido").select_index(indice).run()
    return at


def test_criar_pedido_pela_tela_nao_mexe_em_estoque_nem_financeiro(contas, agua, banco, monkeypatch):
    chefe, op = contas
    caixa.abrir(op.id, "40")
    antes = contagens(banco)
    at = criar_pela_tela(abrir(monkeypatch), agua, 2)
    assert not at.exception and not at.error
    assert any("Pedido #" in s.value and "criado" in s.value for s in at.success)
    [doc] = svc_pedidos.listar(op.id)
    assert doc["tipo"] == "pedido" and doc["status"] == "aberto" and doc["total"] == Decimal("16.00")
    assert contagens(banco) == antes and saldo(chefe, agua) == 10
    assert caixa.resumo(op.id, caixa.sessao_atual(op.id)["id"])["esperado"] == Decimal("40.00")
    # o formulário voltou limpo
    assert "Total cotado" not in [m.label for m in at.metric]


def test_orcamento_sem_itens_nao_aparece_e_nao_grava(contas, agua, banco, monkeypatch):
    _, op = contas
    at = abrir(monkeypatch)
    assert not at.exception
    assert "ped_criar_0" not in [b.key for b in at.button]
    assert svc_pedidos.listar(op.id) == []


def test_converter_pela_tela_usa_o_preco_cotado_e_vincula_a_venda(contas, agua, banco, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    at = criar_pela_tela(abrir(monkeypatch), agua, 2, "orcamento")
    [doc] = svc_pedidos.listar(op.id)
    produtos.atualizar(chefe.id, agua["id"], agua["categoria_id"], agua["codigo_barras"], agua["nome"], "9.50", 5, "4.00")

    at = abrir_documento(abrir(monkeypatch))
    assert not at.exception and not at.error
    assert "Converter em venda" in [b.label for b in at.button]
    at.number_input(key=f"conv_recebido_{doc['id']}").set_value(10.0).run()
    assert any("Faltam R$ 6,00" in w.value for w in at.warning)
    assert at.button(key=f"conv_{doc['id']}").disabled
    at.number_input(key=f"conv_recebido_{doc['id']}").set_value(20.0).run()
    assert next(m.value for m in at.metric if m.label == "Troco") == "R$ 4,00"
    at.button(key=f"conv_{doc['id']}").click().run()

    assert not at.exception and not at.error
    assert any("Convertido em venda" in s.value for s in at.success)
    [venda] = svc.listar(chefe.id)
    detalhe = svc.obter(op.id, venda["id"])
    assert detalhe["pedido_id"] == doc["id"] and detalhe["total"] == Decimal("16.00")  # cotado 8,00, não 9,50
    assert detalhe["itens"][0]["preco_unitario"] == Decimal("8.00")
    assert saldo(chefe, agua) == 8 and caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("56.00")
    convertido = svc_pedidos.obter(op.id, doc["id"])
    assert convertido["status"] == "convertido" and convertido["venda_id"] == venda["id"]


def test_documento_convertido_nao_oferece_nova_conversao_nem_cancelamento(contas, agua, banco, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    doc = svc_pedidos.criar(op.id, "pedido", [(agua["id"], 1)])
    svc_pedidos.converter(op.id, doc["id"], sessao["id"], "pix", svc.nova_chave(), None)
    antes = contagens(banco)
    at = abrir(monkeypatch)
    at.selectbox(key="ped_filtro_situacao").select_index(0).run()
    abrir_documento(at)
    assert not at.exception and not at.error
    assert any(f"venda #{svc.listar(chefe.id)[0]['id']}" in s.value for s in at.success)
    rotulos = [b.label for b in at.button]
    assert "Converter em venda" not in rotulos and "Cancelar pedido" not in rotulos
    with pytest.raises(RegraDeNegocio, match="convertido"):
        svc_pedidos.converter(op.id, doc["id"], sessao["id"], "pix", svc.nova_chave(), None)
    assert contagens(banco) == antes


def test_caixa_fechado_bloqueia_a_conversao_mas_deixa_cancelar(contas, agua, banco, monkeypatch):
    _, op = contas
    doc = svc_pedidos.criar(op.id, "pedido", [(agua["id"], 1)])
    at = abrir_documento(abrir(monkeypatch))
    assert not at.exception
    assert any("caixa está fechado" in w.value for w in at.warning)
    assert "Converter em venda" not in [b.label for b in at.button]
    at.button(key=f"cancelar_ped_{doc['id']}").click().run()
    assert not at.exception and not at.error
    assert any("cancelado" in s.value for s in at.success)
    assert svc_pedidos.obter(op.id, doc["id"])["status"] == "cancelado"


def test_cancelar_pela_tela_nao_mexe_em_nada(contas, agua, banco, monkeypatch):
    chefe, op = contas
    caixa.abrir(op.id, "40")
    doc = svc_pedidos.criar(op.id, "orcamento", [(agua["id"], 3)])
    antes = contagens(banco)
    at = abrir_documento(abrir(monkeypatch))
    at.button(key=f"cancelar_ped_{doc['id']}").click().run()
    assert not at.exception and not at.error
    assert any(f"Orçamento #{doc['id']} cancelado" in s.value for s in at.success)
    assert contagens(banco) == antes and saldo(chefe, agua) == 10


def test_estoque_insuficiente_na_conversao_mantem_o_documento_aberto(contas, agua, banco, monkeypatch):
    chefe, op = contas
    caixa.abrir(op.id, "40")
    doc = svc_pedidos.criar(op.id, "pedido", [(agua["id"], 9)])
    estoque.contar(chefe.id, "Perda", {agua["id"]: 3})
    at = abrir_documento(abrir(monkeypatch))
    at.radio(key=f"conv_meio_{doc['id']}").set_value("pix").run()
    at.button(key=f"conv_{doc['id']}").click().run()
    assert at.error and "Estoque insuficiente" in at.error[0].value
    assert svc_pedidos.obter(op.id, doc["id"])["status"] == "aberto" and svc.listar(chefe.id) == []


def test_gestor_tambem_ve_a_aba(contas, agua, monkeypatch):
    _, op = contas
    svc_pedidos.criar(op.id, "pedido", [(agua["id"], 1)])
    at = abrir(monkeypatch, GESTOR)
    assert not at.exception and not at.error
    assert [t.label for t in at.tabs] == ["Vender", "Histórico", "Orçamentos e pedidos"]


def test_operador_ve_so_os_proprios_orcamentos_e_pedidos(contas, agua, monkeypatch):
    chefe, op = contas
    meu = svc_pedidos.criar(op.id, "pedido", [(agua["id"], 1)])
    alheio = svc_pedidos.criar(chefe.id, "orcamento", [(agua["id"], 2)])
    at = abrir(monkeypatch)
    assert not at.exception and not at.error
    assert any("Meus orçamentos e pedidos" in m.value for m in at.markdown)
    assert list(at.dataframe[-1].value["Nº"]) == [f"#{meu['id']}"]
    assert len(at.selectbox(key="ped_escolhido").options) == 1
    gestor = abrir(monkeypatch, GESTOR)
    assert sorted(gestor.dataframe[-1].value["Nº"]) == sorted([f"#{meu['id']}", f"#{alheio['id']}"])


def test_pedido_convertido_pelo_gestor_nao_quebra_a_tela_do_operador(contas, agua, monkeypatch):
    chefe, op = contas
    sessao = caixa.abrir(op.id, "40")
    doc = svc_pedidos.criar(op.id, "pedido", [(agua["id"], 1)])
    svc_pedidos.converter(chefe.id, doc["id"], sessao["id"], "pix", svc.nova_chave(), None)
    at = abrir(monkeypatch)
    at.selectbox(key="ped_filtro_situacao").select_index(0).run()
    abrir_documento(at)
    assert not at.exception and not at.error
    assert any("Convertido na venda" in s.value for s in at.success)
