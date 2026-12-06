"""Inventário por contagem (só gestor): ajusta o saldo do sistema para o que foi contado."""
import pandas as pd
import streamlit as st

from kaxa import auth, ui
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.services import estoque as svc

ator = auth.exigir_acesso(Funcao.ESTOQUE)
st.title("Inventário")
ui.mostrar_aviso()
st.caption(
    "Preencha **Contado** só dos produtos que você contou. O sistema ajusta o saldo pela diferença "
    "(contado − saldo do sistema) e registra o motivo e o responsável no histórico."
)

busca = st.text_input("Filtrar produtos por nome, código ou código de barras (inteiro)")
linhas = svc.saldos(ator.id, busca, incluir_inativos=True)

if not linhas:
    st.info("Nenhum produto encontrado.")
    st.stop()

with st.form("inventario"):
    tabela = st.data_editor(
        pd.DataFrame({
            "id": [p["id"] for p in linhas],
            "Código": [p["codigo"] for p in linhas],
            "Produto": [p["nome"] + ("" if p["ativo"] else " (inativo)") for p in linhas],
            "Saldo no sistema": [p["quantidade"] for p in linhas],
            "Contado": pd.array([None] * len(linhas), dtype="Int64"),
        }),
        hide_index=True,
        width="stretch",
        disabled=["id", "Código", "Produto", "Saldo no sistema"],
        column_order=["Código", "Produto", "Saldo no sistema", "Contado"],
        column_config={"Contado": st.column_config.NumberColumn(min_value=0, step=1)},
        key="contagem",
    )
    motivo = st.text_input("Motivo da contagem (obrigatório)", placeholder="Ex.: inventário mensal, quebra, avaria")
    enviar = st.form_submit_button("Aplicar contagem", type="primary")

if enviar:
    contados = tabela.dropna(subset=["Contado"])
    contagens = {int(linha["id"]): int(linha["Contado"]) for _, linha in contados.iterrows()}
    try:
        resultado = svc.contar(ator.id, motivo, contagens)
    except RegraDeNegocio as erro:
        st.error(str(erro))
    else:
        total, ajustes = len(resultado["itens"]), resultado["ajustes"]
        st.session_state["_aviso"] = (
            f"Contagem registrada: {total} produto(s) contado(s), {ajustes} ajustado(s)."
            if ajustes else f"Contagem registrada: {total} produto(s) contado(s), sem diferenças."
        )
        st.rerun()
