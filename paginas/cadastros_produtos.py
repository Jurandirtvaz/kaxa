"""Manutenção de produtos (só gestor)."""
import pandas as pd
import streamlit as st

from kaxa import auth, ui
from kaxa.permissoes import Funcao
from kaxa.services import categorias as svc_categorias
from kaxa.services import produtos as svc

ator = auth.exigir_acesso(Funcao.CADASTROS)
st.title("Produtos")
ui.mostrar_aviso()

col_busca, col_inativos = st.columns([3, 1], vertical_alignment="bottom")
busca = col_busca.text_input("Buscar por nome, código ou código de barras (inteiro)")
inativos = col_inativos.checkbox("Mostrar inativos", value=True)
linhas = svc.listar(ator.id, busca, inativos)

if linhas:
    st.dataframe(
        pd.DataFrame({
            "Código": [p["codigo"] for p in linhas],
            "Código de barras": [p["codigo_barras"] or "" for p in linhas],
            "Nome": [p["nome"] for p in linhas],
            "Categoria": [p["categoria_nome"] for p in linhas],
            "Custo (R$)": [None if p["custo"] is None else float(p["custo"]) for p in linhas],
            "Preço (R$)": [float(p["preco_venda"]) for p in linhas],
            "Margem (%)": [
                None if p["custo"] is None else round(float((p["preco_venda"] - p["custo"]) / p["preco_venda"] * 100), 1)
                for p in linhas
            ],
            "Estoque mínimo": [p["estoque_minimo"] for p in linhas],
            "Ativo": ["sim" if p["ativo"] else "não" for p in linhas],
        }),
        hide_index=True,
        width="stretch",
        column_config={"Preço (R$)": st.column_config.NumberColumn(format="%.2f")},
    )
else:
    st.info("Nenhum produto encontrado.")

categorias_todas = svc_categorias.listar(ator.id)
ativas = {c["id"]: c["nome"] for c in categorias_todas if c["ativo"]}

st.subheader("Novo produto")
if not ativas:
    st.warning("Cadastre uma categoria ativa antes de criar produtos.")
else:
    with st.form("novo_produto", clear_on_submit=True):
        categoria_id = st.selectbox("Categoria", list(ativas), format_func=ativas.get)
        col1, col2 = st.columns(2)
        col1.text_input("Código (automático)", value=str(svc.proximo_codigo(ator.id)), disabled=True)
        barras = col2.text_input("Código de barras (opcional)")
        nome = st.text_input("Nome")
        col3, col4 = st.columns(2)
        preco = col3.number_input("Preço de venda (R$)", min_value=0.01, step=0.01, format="%.2f")
        custo = col4.text_input("Custo / preço de compra (R$, opcional)")
        minimo = st.number_input("Estoque mínimo", min_value=0, step=1)
        if st.form_submit_button("Cadastrar", type="primary"):
            ui.executar(svc.criar, ator.id, categoria_id, barras, nome, preco, minimo, custo, sucesso="Produto cadastrado.")

if linhas:
    st.subheader("Editar produto")
    por_id = {p["id"]: p for p in linhas}
    alvo = por_id[st.selectbox(
        "Selecione", list(por_id),
        format_func=lambda i: f"{por_id[i]['codigo']} — {por_id[i]['nome']}{'' if por_id[i]['ativo'] else ' (inativo)'}",
    )]
    nomes_categoria = {c["id"]: c["nome"] for c in categorias_todas}
    opcoes = list(ativas) if alvo["categoria_id"] in ativas else [alvo["categoria_id"], *ativas]
    with st.form(f"editar_produto_{alvo['id']}"):
        categoria_id = st.selectbox(
            "Categoria", opcoes, index=opcoes.index(alvo["categoria_id"]),
            format_func=lambda i: nomes_categoria[i] + ("" if i in ativas else " (inativa)"),
        )
        col1, col2 = st.columns(2)
        col1.text_input("Código", value=alvo["codigo"], disabled=True)
        barras = col2.text_input("Código de barras", value=alvo["codigo_barras"] or "")
        nome = st.text_input("Nome", value=alvo["nome"])
        col3, col4 = st.columns(2)
        preco = col3.number_input("Preço de venda (R$)", min_value=0.01, step=0.01, format="%.2f", value=float(alvo["preco_venda"]))
        custo = col4.text_input("Custo / preço de compra (R$, opcional)", value="" if alvo["custo"] is None else f"{alvo['custo']:.2f}")
        minimo = st.number_input("Estoque mínimo", min_value=0, step=1, value=int(alvo["estoque_minimo"]))
        if st.form_submit_button("Salvar alterações"):
            ui.executar(svc.atualizar, ator.id, alvo["id"], categoria_id, barras, nome, preco, minimo, custo, sucesso="Alterações salvas.")
    st.caption("Preço e custo novos valem daqui em diante. Vendas e compras já feitas mantêm o valor da época.")

    col_ativo, col_remover = st.columns(2)
    with col_ativo:
        if alvo["ativo"]:
            if st.button("Inativar"):
                ui.executar(svc.definir_ativo, ator.id, alvo["id"], False, sucesso="Produto inativado. Não aparece mais para novas vendas.")
        elif st.button("Reativar", type="primary"):
            ui.executar(svc.definir_ativo, ator.id, alvo["id"], True, sucesso="Produto reativado.")
    with col_remover:
        confirmar = st.checkbox("Confirmo a remoção", key=f"confirma_prod_{alvo['id']}")
        if st.button("Remover", disabled=not confirmar):
            ui.executar(svc.remover, ator.id, alvo["id"], sucesso="Produto removido.")
        st.caption("Só remove produto sem histórico; senão, inative.")
