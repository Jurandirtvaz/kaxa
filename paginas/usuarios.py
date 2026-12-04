"""Gestão de usuários: pré-cadastro, perfil, ativação e desativação (só gestor)."""
import pandas as pd
import streamlit as st

from kaxa import auth
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.services import usuarios as svc

ator = auth.exigir_acesso(Funcao.USUARIOS)

st.title("Usuários")


def _executar(acao, *args) -> None:
    try:
        acao(ator.id, *args)
    except (RegraDeNegocio, AcessoNegado) as erro:
        st.error(str(erro))
    else:
        st.rerun()


linhas = svc.listar(ator.id)
if linhas:
    st.dataframe(
        pd.DataFrame(
            {
                "Nome": [u["nome"] for u in linhas],
                "E-mail": [u["email"] for u in linhas],
                "Perfil": [u["perfil"] for u in linhas],
                "Status": [u["status"] for u in linhas],
                "Google vinculado": ["sim" if u["google_sub"] else "não" for u in linhas],
                "Último acesso": [u["ultimo_acesso_em"] for u in linhas],
            }
        ),
        hide_index=True,
        width="stretch",
    )

st.subheader("Pré-cadastrar acesso")
st.caption("A pessoa entra com o Google usando este e-mail e a conta é vinculada no primeiro login.")
with st.form("pre_cadastro", clear_on_submit=True):
    email = st.text_input("E-mail Google")
    nome = st.text_input("Nome")
    perfil = st.selectbox("Perfil", svc.PERFIS, index=1)
    if st.form_submit_button("Pré-cadastrar"):
        _executar(svc.pre_cadastrar, email, nome, perfil)

if linhas:
    st.subheader("Alterar usuário")
    por_rotulo = {f"{u['nome']} <{u['email']}> — {u['perfil']}, {u['status']}": u for u in linhas}
    alvo = por_rotulo[st.selectbox("Usuário", list(por_rotulo))]
    col_perfil, col_status = st.columns(2)
    with col_perfil:
        novo_perfil = st.selectbox("Perfil", svc.PERFIS, index=svc.PERFIS.index(alvo["perfil"]), key="novo_perfil")
        if st.button("Salvar perfil"):
            _executar(svc.alterar_perfil, alvo["id"], novo_perfil)
    with col_status:
        if alvo["status"] == "ativo":
            if st.button("Desativar acesso"):
                _executar(svc.definir_status, alvo["id"], "inativo")
        elif st.button("Ativar acesso", type="primary"):
            _executar(svc.definir_status, alvo["id"], "ativo")
