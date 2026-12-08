"""Saldo atual e histórico de movimentos (só gestor)."""
import pandas as pd
import streamlit as st

from kaxa import auth
from kaxa.permissoes import Funcao
from kaxa.relogio import FUSO
from kaxa.services import estoque as svc

ator = auth.exigir_acesso(Funcao.ESTOQUE)
st.title("Estoque")
st.caption("Posição atual do local de estoque, no momento em que a página foi carregada.")

col_busca, col_filtros = st.columns([3, 2], vertical_alignment="bottom")
busca = col_busca.text_input("Buscar por nome, código ou código de barras (inteiro)")
with col_filtros:
    abaixo = st.checkbox("Só abaixo do mínimo")
    inativos = st.checkbox("Mostrar produtos inativos")
linhas = svc.saldos(ator.id, busca, inativos, abaixo)

if linhas:
    st.dataframe(
        pd.DataFrame({
            "Código": [p["codigo"] for p in linhas],
            "Produto": [p["nome"] for p in linhas],
            "Categoria": [p["categoria_nome"] for p in linhas],
            "Saldo": [p["quantidade"] for p in linhas],
            "Mínimo": [p["estoque_minimo"] for p in linhas],
            "Situação": ["Abaixo do mínimo" if p["abaixo_minimo"] else "Ok" for p in linhas],
            "Atualizado em": [
                p["atualizado_em"].astimezone(FUSO).strftime("%d/%m/%Y %H:%M")
                if p["atualizado_em"] else ""
                for p in linhas
            ],
        }),
        hide_index=True,
        width="stretch",
    )
else:
    st.info("Nenhum produto encontrado.")

st.subheader("Histórico de movimentos")
por_id = {p["id"]: p for p in linhas}
escolha = st.selectbox(
    "Produto", [None, *por_id],
    format_func=lambda i: "Todos os produtos" if i is None else f"{por_id[i]['codigo']} — {por_id[i]['nome']}",
)
movimentos = svc.historico(ator.id, escolha)
if movimentos:
    st.dataframe(
        pd.DataFrame({
            "Data": [m["criado_em"].astimezone(FUSO).strftime("%d/%m/%Y %H:%M") for m in movimentos],
            "Produto": [m["produto_nome"] for m in movimentos],
            "Tipo": [m["tipo"].replace("_", " ") for m in movimentos],
            "Quantidade": [m["quantidade"] for m in movimentos],
            "Saldo após": [m["saldo_apos"] for m in movimentos],
            "Origem": [m["origem"] for m in movimentos],
            "Motivo": [m["motivo"] or "" for m in movimentos],
            "Responsável": [m["responsavel"] for m in movimentos],
        }),
        hide_index=True,
        width="stretch",
    )
    st.caption("Mostra os 200 movimentos mais recentes.")
else:
    st.info("Nenhum movimento registrado.")
