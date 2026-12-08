"""Meu perfil: mostra quem entrou e com qual perfil. Abre pelo cartão do usuário na lateral."""
import streamlit as st

from kaxa import auth
from kaxa.db import consultar_um
from kaxa.permissoes import Funcao

ident = auth.exigir_login()
usuario = auth.exigir_acesso(Funcao.CONSULTA_PDV)  # qualquer perfil ativo

st.title("Meu perfil")
col_foto, col_dados = st.columns([1, 6])
if ident.foto:
    col_foto.image(ident.foto, width=72)
col_dados.subheader(usuario.nome)
col_dados.write(ident.email)
col_dados.caption(f"Perfil: {usuario.perfil}")

st.button("Sair", on_click=auth.sair)

with st.expander("Diagnóstico de conexão"):
    try:
        info = consultar_um("SELECT current_database() AS banco, now() AS agora")
        st.success(f"Conectado ao banco **{info['banco']}** — {info['agora']:%d/%m/%Y %H:%M:%S}")
    except Exception as erro:
        st.error(f"Falha na conexão: {erro}")
