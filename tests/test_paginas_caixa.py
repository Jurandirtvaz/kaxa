from decimal import Decimal
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth
from kaxa.services import caixa as svc
from kaxa.services import usuarios as svc_usuarios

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


def abrir(monkeypatch, conta=OPERADOR):
    sub, email = conta
    monkeypatch.setattr(st, "user", {"is_logged_in": True, "sub": sub, "email": email, "name": "X", "email_verified": True})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    return AppTest.from_file(str(RAIZ / "paginas" / "caixa.py"), default_timeout=60).run()


def botao(at, rotulo):
    return next(b for b in at.button if b.label == rotulo)


def metrica(at, rotulo):
    return next(m.value for m in at.metric if m.label == rotulo)


def test_operador_e_gestor_abrem_a_pagina_com_o_caixa_fechado(contas, monkeypatch):
    for conta in (OPERADOR, GESTOR):
        at = abrir(monkeypatch, conta)
        assert not at.exception and not at.error
        assert any("caixa está fechado" in i.value for i in at.info)
        assert [b.label for b in at.button] == ["Abrir caixa"]
        assert not at.metric  # nada de saldo sem sessão


def test_abrir_o_caixa_pela_tela_com_fundo(contas, monkeypatch):
    _, op = contas
    at = abrir(monkeypatch)
    at.number_input[0].set_value(40.0)
    botao(at, "Abrir caixa").click().run()
    assert not at.exception and not at.error
    assert any("Caixa aberto." in s.value for s in at.success)
    sessao = svc.sessao_atual(op.id)
    assert sessao["fundo_inicial"] == Decimal("40.00")
    assert metrica(at, "Fundo inicial") == "R$ 40,00" and metrica(at, "Esperado na gaveta") == "R$ 40,00"
    assert {"Suprimento", "Sangria", "Fechar caixa"} <= {b.label for b in at.button}
    assert "Abrir caixa" not in [b.label for b in at.button]  # um caixa aberto por vez


def test_suprimento_e_sangria_pela_tela_atualizam_o_esperado(contas, monkeypatch):
    _, op = contas
    svc.abrir(op.id, "40")
    at = abrir(monkeypatch)
    at.number_input(key="suprimento_valor").set_value(10.0)
    at.text_input(key="suprimento_motivo").set_value("Troco para o turno")
    botao(at, "Suprimento").click().run()
    assert not at.exception and not at.error
    assert metrica(at, "Esperado na gaveta") == "R$ 50,00"

    at.number_input(key="sangria_valor").set_value(5.0)
    at.text_input(key="sangria_motivo").set_value("Pagamento do entregador")
    botao(at, "Sangria").click().run()
    assert not at.exception and not at.error
    assert metrica(at, "Esperado na gaveta") == "R$ 45,00"
    assert metrica(at, "Suprimentos") == "R$ 10,00" and metrica(at, "Sangrias") == "R$ 5,00"
    tabela = at.dataframe[0].value
    assert list(tabela["Tipo"]) == ["Fundo inicial", "Suprimento", "Sangria"]
    assert list(tabela["Valor"]) == ["R$ 40,00", "R$ 10,00", "R$ -5,00"]
    assert list(tabela["Motivo"]) == ["", "Troco para o turno", "Pagamento do entregador"]


def test_movimento_sem_motivo_ou_acima_do_esperado_mostra_erro_e_nao_grava(contas, monkeypatch):
    _, op = contas
    svc.abrir(op.id, "40")
    at = abrir(monkeypatch)
    at.number_input(key="sangria_valor").set_value(5.0)
    botao(at, "Sangria").click().run()
    assert at.error and "motivo" in at.error[0].value

    at.number_input(key="sangria_valor").set_value(100.0)
    at.text_input(key="sangria_motivo").set_value("Deposito")
    botao(at, "Sangria").click().run()
    assert at.error and "maior que o dinheiro esperado" in at.error[0].value
    assert svc.resumo(op.id, svc.sessao_atual(op.id)["id"])["esperado"] == Decimal("40.00")


def test_fechar_exige_valor_e_confirmacao_e_registra_a_diferenca(contas, monkeypatch):
    _, op = contas
    sessao = svc.abrir(op.id, "40")
    svc.suprimento(op.id, sessao["id"], "10", "Troco")
    svc.sangria(op.id, sessao["id"], "5", "Entregador")

    at = abrir(monkeypatch)
    assert botao(at, "Fechar caixa").disabled  # sem valor contado nem confirmação
    at.number_input(key="contado").set_value(44.0).run()
    assert any("Diferença prevista: R$ -1,00 (falta)" in w.value for w in at.warning)
    assert botao(at, "Fechar caixa").disabled  # falta confirmar
    at.checkbox(key="confirma_fechar").check().run()
    assert not botao(at, "Fechar caixa").disabled
    botao(at, "Fechar caixa").click().run()

    assert not at.exception and not at.error
    assert any("Esperado R$ 45,00, contado R$ 44,00: falta de R$ 1,00" in s.value for s in at.success)
    assert svc.sessao_atual(op.id) is None
    [fechada, *_] = svc.listar_sessoes(op.id)
    assert fechada["diferenca"] == Decimal("-1.00")
    assert [b.label for b in at.button] == ["Abrir caixa"]  # caixa fechado de novo
    historico = at.dataframe[0].value
    assert list(historico["Situação"]) == ["Fechada"]
    assert list(historico["Diferença"]) == ["R$ -1,00"]


def test_historico_mostra_turnos_abertos_e_fechados(contas, monkeypatch):
    chefe, op = contas
    primeira = svc.abrir(op.id, "40")
    svc.fechar(op.id, primeira["id"], "40")
    svc.abrir(chefe.id, "20")
    at = abrir(monkeypatch, GESTOR)
    assert not at.exception and not at.error
    historico = at.dataframe[-1].value
    assert list(historico["Situação"]) == ["Aberta", "Fechada"]
    assert list(historico["Aberto por"]) == ["Chefe", "Operadora"]


def test_pagina_exige_login_e_perfil_ativo(contas, monkeypatch):
    chefe, op = contas
    svc_usuarios.definir_status(chefe.id, op.id, "inativo")
    at = abrir(monkeypatch)
    assert not at.exception
    assert at.error and "Abrir caixa" not in [b.label for b in at.button]
