from pathlib import Path

import psycopg
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from kaxa import auth, permissoes
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.services import usuarios as svc

RAIZ = Path(__file__).resolve().parent.parent
GESTORES = ["chefe@exemplo.com"]


def entrar(sub, email, nome="Fulano"):
    return svc.resolver_acesso(sub, email, nome, GESTORES)


def gestor_e_operador():
    chefe = entrar("sub-chefe", "chefe@exemplo.com", "Chefe")
    svc.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = entrar("sub-op", "op@exemplo.com", "Operadora")
    return chefe, op


# ---- provisionamento e vínculo

def test_primeiro_gestor_vem_dos_gestores_iniciais(banco):
    chefe = entrar("sub-chefe", "Chefe@Exemplo.com")
    assert (chefe.perfil, chefe.status) == ("gestor", "ativo")


def test_conta_desconhecida_fica_pendente_sem_acesso(banco):
    u = entrar("sub-x", "estranho@exemplo.com")
    assert (u.perfil, u.status) == ("operador", "pendente")
    with banco() as conn, pytest.raises(AcessoNegado):
        permissoes.exigir(conn, u.id, Funcao.CAIXA)


def test_pre_cadastro_vincula_google_no_primeiro_login(banco):
    chefe, op = gestor_e_operador()
    assert (op.perfil, op.status) == ("operador", "ativo")
    assert entrar("sub-op", "op@exemplo.com").id == op.id  # login repetido: mesmo usuário
    with banco() as conn:
        assert conn.execute("SELECT google_sub FROM usuario WHERE id = %s", (op.id,)).fetchone()["google_sub"] == "sub-op"


def test_email_vinculado_a_outra_conta_google_e_negado(banco):
    gestor_e_operador()
    with pytest.raises(AcessoNegado):
        entrar("sub-intruso", "op@exemplo.com")


def test_email_duplicado_no_pre_cadastro(banco):
    chefe, _ = gestor_e_operador()
    with pytest.raises(RegraDeNegocio):
        svc.pre_cadastrar(chefe.id, "OP@exemplo.com", "Outra", "operador")


# ---- autorização

def test_operador_nao_usa_funcoes_de_gestao(banco):
    _, op = gestor_e_operador()
    with banco() as conn:
        for funcao in (Funcao.USUARIOS, Funcao.COMPRAS, Funcao.CADASTROS, Funcao.CANCELAR_VENDA, Funcao.HISTORICO_VENDAS, Funcao.FINANCEIRO):
            with pytest.raises(AcessoNegado):
                permissoes.exigir(conn, op.id, funcao)
        for funcao in (Funcao.CAIXA, Funcao.VENDA, Funcao.CONSULTA_PDV):
            assert permissoes.exigir(conn, op.id, funcao)["id"] == op.id
    with pytest.raises(AcessoNegado):
        svc.listar(op.id)
    with pytest.raises(AcessoNegado):
        svc.definir_status(op.id, op.id, "inativo")


def test_gestor_autorizado_tem_todas_as_funcoes(banco):
    chefe, _ = gestor_e_operador()
    with banco() as conn:
        for funcao in Funcao:
            assert permissoes.exigir(conn, chefe.id, funcao)["id"] == chefe.id


def test_sem_identificacao_nao_opera(banco):
    with banco() as conn, pytest.raises(AcessoNegado):
        permissoes.exigir(conn, None, Funcao.CAIXA)


def test_desativacao_bloqueia_a_proxima_operacao(banco):
    chefe, op = gestor_e_operador()
    with banco() as conn:
        permissoes.exigir(conn, op.id, Funcao.CAIXA)
    svc.definir_status(chefe.id, op.id, "inativo")
    with banco() as conn, pytest.raises(AcessoNegado):
        permissoes.exigir(conn, op.id, Funcao.CAIXA)
    assert entrar("sub-op", "op@exemplo.com").status == "inativo"
    svc.definir_status(chefe.id, op.id, "ativo")
    with banco() as conn:
        permissoes.exigir(conn, op.id, Funcao.CAIXA)


def test_pendente_so_entra_depois_de_ativado(banco):
    chefe = entrar("sub-chefe", "chefe@exemplo.com")
    novo = entrar("sub-novo", "novo@exemplo.com")
    svc.definir_status(chefe.id, novo.id, "ativo")
    with banco() as conn:
        permissoes.exigir(conn, novo.id, Funcao.CAIXA)


def test_nao_remove_o_ultimo_gestor_ativo(banco):
    chefe, _ = gestor_e_operador()
    with pytest.raises(RegraDeNegocio):
        svc.definir_status(chefe.id, chefe.id, "inativo")
    with pytest.raises(RegraDeNegocio):
        svc.alterar_perfil(chefe.id, chefe.id, "operador")
    svc.alterar_perfil(chefe.id, 2, "gestor")  # promove o operador
    svc.alterar_perfil(chefe.id, chefe.id, "operador")  # agora há outro gestor ativo


# ---- restrições do banco

def test_banco_rejeita_perfil_e_status_invalidos(banco):
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO usuario (email, nome, perfil) VALUES ('a@b.c', 'A', 'dono')")
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO usuario (email, nome, status) VALUES ('a@b.c', 'A', 'talvez')")
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO usuario (email, nome) VALUES ('MAIUSCULO@B.C', 'A')")


# ---- acesso direto a páginas (URL)

def _pagina(monkeypatch, arquivo, sub, email):
    monkeypatch.setattr(st, "user", {"is_logged_in": True, "sub": sub, "email": email, "name": "X", "email_verified": True})
    monkeypatch.setattr(auth, "_gestores_iniciais", lambda: GESTORES)
    return AppTest.from_file(str(RAIZ / "paginas" / arquivo), default_timeout=30).run()


def test_url_direta_operador_nao_ve_gestao(banco, monkeypatch):
    gestor_e_operador()
    at = _pagina(monkeypatch, "usuarios.py", "sub-op", "op@exemplo.com")
    assert not at.exception
    assert at.error and "permissão" in at.error[0].value
    assert not at.dataframe and not at.text_input


def test_url_direta_gestor_entra(banco, monkeypatch):
    gestor_e_operador()
    at = _pagina(monkeypatch, "usuarios.py", "sub-chefe", "chefe@exemplo.com")
    assert not at.exception
    assert not at.error
    assert at.dataframe


def test_url_direta_sem_cadastro_ativo_e_negada(banco, monkeypatch):
    at = _pagina(monkeypatch, "usuarios.py", "sub-x", "estranho@exemplo.com")
    assert not at.exception
    assert at.error and "aprovação" in at.error[0].value
    assert not at.dataframe
