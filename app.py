import streamlit as st

from kaxa import auth

st.set_page_config(page_title="Kaxa", page_icon="🛒", layout="wide")

# Visitante só enxerga a página de entrada: as internas nem entram na navegação.
# Cada página interna ainda chama auth.exigir_login() por segurança.
if auth.identidade() is None:
    paginas = [st.Page("paginas/entrada.py", title="Entrada", default=True)]
else:
    paginas = [st.Page("paginas/identificacao.py", title="Identificação", default=True)]

st.navigation(paginas).run()
