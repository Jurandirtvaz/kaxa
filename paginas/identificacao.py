"""Tela autenticada provisória (até a etapa 04): mostra quem entrou."""
import streamlit as st

from kaxa import auth
from kaxa.db import consultar_um

ident = auth.exigir_login()

st.title("Identificação")
col_foto, col_dados = st.columns([1, 6])
if ident.foto:
    col_foto.image(ident.foto, width=72)
col_dados.subheader(ident.nome)
col_dados.write(ident.email)
col_dados.caption(f"ID Google: {ident.sub}")

st.button("Sair", on_click=auth.sair)

with st.expander("Diagnóstico de conexão"):
    try:
        info = consultar_um("SELECT current_database() AS banco, now() AS agora")
        st.success(f"Conectado ao banco **{info['banco']}** — {info['agora']:%d/%m/%Y %H:%M:%S}")
    except Exception as erro:
        st.error(f"Falha na conexão: {erro}")
