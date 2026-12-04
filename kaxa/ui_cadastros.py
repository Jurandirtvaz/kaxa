"""Telas de manutenção de fornecedores e clientes, que têm os mesmos campos."""
import pandas as pd
import streamlit as st

from kaxa import auth, ui
from kaxa.permissoes import Funcao
from kaxa.services import parceiros as svc


def pagina_parceiros(tipo: str, singular: str, plural: str) -> None:
    ator = auth.exigir_acesso(Funcao.CADASTROS)
    st.title(plural)
    ui.mostrar_aviso()

    col_busca, col_inativos = st.columns([3, 1], vertical_alignment="bottom")
    busca = col_busca.text_input("Buscar por nome ou documento", key=f"busca_{tipo}")
    inativos = col_inativos.checkbox("Mostrar inativos", value=True, key=f"inativos_{tipo}")
    linhas = svc.listar(ator.id, tipo, busca, inativos)

    if linhas:
        st.dataframe(
            pd.DataFrame({
                "Nome": [r["nome"] for r in linhas],
                "Documento": [r["documento"] or "" for r in linhas],
                "Telefone": [r["telefone"] or "" for r in linhas],
                "E-mail": [r["email"] or "" for r in linhas],
                "Ativo": ["sim" if r["ativo"] else "não" for r in linhas],
            }),
            hide_index=True,
            width="stretch",
        )
    else:
        st.info("Nenhum registro encontrado.")

    st.subheader(f"Novo {singular}")
    with st.form(f"novo_{tipo}", clear_on_submit=True):
        nome = st.text_input("Nome")
        documento = st.text_input("CPF ou CNPJ (opcional)")
        telefone = st.text_input("Telefone (opcional)")
        email = st.text_input("E-mail (opcional)")
        if st.form_submit_button("Cadastrar", type="primary"):
            ui.executar(svc.criar, ator.id, tipo, nome, documento, telefone, email, sucesso=f"{singular.capitalize()} cadastrado.")

    if not linhas:
        return
    st.subheader(f"Editar {singular}")
    por_id = {r["id"]: r for r in linhas}
    alvo = por_id[st.selectbox(
        "Selecione", list(por_id), format_func=lambda i: f"{por_id[i]['nome']}{'' if por_id[i]['ativo'] else ' (inativo)'}",
        key=f"alvo_{tipo}",
    )]
    with st.form(f"editar_{tipo}_{alvo['id']}"):
        nome = st.text_input("Nome", value=alvo["nome"])
        documento = st.text_input("CPF ou CNPJ", value=alvo["documento"] or "")
        telefone = st.text_input("Telefone", value=alvo["telefone"] or "")
        email = st.text_input("E-mail", value=alvo["email"] or "")
        if st.form_submit_button("Salvar alterações"):
            ui.executar(svc.atualizar, ator.id, tipo, alvo["id"], nome, documento, telefone, email, sucesso="Alterações salvas.")

    col_ativo, col_remover = st.columns(2)
    with col_ativo:
        if alvo["ativo"]:
            if st.button("Inativar", key=f"inativar_{tipo}"):
                ui.executar(svc.definir_ativo, ator.id, tipo, alvo["id"], False, sucesso="Registro inativado.")
        elif st.button("Reativar", key=f"reativar_{tipo}", type="primary"):
            ui.executar(svc.definir_ativo, ator.id, tipo, alvo["id"], True, sucesso="Registro reativado.")
    with col_remover:
        confirmar = st.checkbox("Confirmo a remoção", key=f"confirma_{tipo}_{alvo['id']}")
        if st.button("Remover", key=f"remover_{tipo}", disabled=not confirmar):
            ui.executar(svc.remover, ator.id, tipo, alvo["id"], sucesso="Registro removido.")
        st.caption("Só remove registro sem histórico; senão, inative.")
