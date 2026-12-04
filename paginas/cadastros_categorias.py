"""Manutenção de categorias (só gestor)."""
import pandas as pd
import streamlit as st

from kaxa import auth, ui
from kaxa.permissoes import Funcao
from kaxa.services import categorias as svc

ator = auth.exigir_acesso(Funcao.CADASTROS)
st.title("Categorias")
ui.mostrar_aviso()

linhas = svc.listar(ator.id)
if linhas:
    st.dataframe(
        pd.DataFrame({
            "Nome": [c["nome"] for c in linhas],
            "Produtos": [c["produtos"] for c in linhas],
            "Ativa": ["sim" if c["ativo"] else "não" for c in linhas],
        }),
        hide_index=True,
        width="stretch",
    )
else:
    st.info("Nenhuma categoria cadastrada. Crie a primeira para poder cadastrar produtos.")

st.subheader("Nova categoria")
with st.form("nova_categoria", clear_on_submit=True):
    nome = st.text_input("Nome")
    if st.form_submit_button("Cadastrar", type="primary"):
        ui.executar(svc.criar, ator.id, nome, sucesso="Categoria cadastrada.")

if linhas:
    st.subheader("Editar categoria")
    por_id = {c["id"]: c for c in linhas}
    alvo = por_id[st.selectbox(
        "Selecione", list(por_id), format_func=lambda i: f"{por_id[i]['nome']}{'' if por_id[i]['ativo'] else ' (inativa)'}"
    )]
    with st.form(f"editar_categoria_{alvo['id']}"):
        novo_nome = st.text_input("Nome", value=alvo["nome"])
        if st.form_submit_button("Salvar nome"):
            ui.executar(svc.atualizar, ator.id, alvo["id"], novo_nome, sucesso="Categoria atualizada.")

    col_ativo, col_remover = st.columns(2)
    with col_ativo:
        if alvo["ativo"]:
            if st.button("Inativar"):
                ui.executar(svc.definir_ativo, ator.id, alvo["id"], False, sucesso="Categoria inativada.")
        elif st.button("Reativar", type="primary"):
            ui.executar(svc.definir_ativo, ator.id, alvo["id"], True, sucesso="Categoria reativada.")
    with col_remover:
        confirmar = st.checkbox("Confirmo a remoção", key=f"confirma_cat_{alvo['id']}")
        if st.button("Remover", disabled=not confirmar):
            ui.executar(svc.remover, ator.id, alvo["id"], sucesso="Categoria removida.")
        st.caption("Só remove categoria sem produtos; senão, inative.")
