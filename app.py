import streamlit as st

from kaxa.db import consultar_um

st.set_page_config(page_title="Kaxa", page_icon="🛒", layout="wide")
st.title("Kaxa")

try:
    info = consultar_um("SELECT current_database() AS banco, now() AS agora")
    st.success(f"Conectado ao banco **{info['banco']}** — {info['agora']:%d/%m/%Y %H:%M:%S}")
except Exception as erro:
    st.error(f"Falha na conexão: {erro}")