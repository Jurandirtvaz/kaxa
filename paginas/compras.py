"""Compras ao fornecedor (só gestor): nova compra com itens, lista com filtros e detalhe da compra."""
from decimal import Decimal

import pandas as pd
import streamlit as st

from kaxa import auth, relogio, ui
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.services import compras as svc
from kaxa.services import parceiros as svc_parceiros
from kaxa.services import produtos as svc_produtos

ROTULO_STATUS = {"aberta": "Pedido aberto", "recebida": "Recebida", "cancelada": "Cancelada"}
ROTULO_TITULO = {"aberto": "A pagar", "liquidado": "Pago", "cancelado": "Cancelado", "estornado": "Estornado"}


def tabela_itens(itens: list[dict], com_codigo: bool = True) -> pd.DataFrame:
    colunas = {}
    if com_codigo:
        colunas["Código"] = [i["produto_codigo"] for i in itens]
    colunas["Produto"] = [i["produto_nome"] for i in itens]
    colunas["Quantidade"] = [i["quantidade"] for i in itens]
    colunas["Custo unitário"] = [ui.brl(i["custo_unitario"]) for i in itens]
    colunas["Subtotal"] = [ui.brl(i["subtotal"]) for i in itens]
    return pd.DataFrame(colunas)


# ---- nova compra

def _adicionar_item(por_produto: dict) -> None:
    """Callback do botão: roda antes da próxima execução, então pode redefinir os campos do item."""
    produto_id = st.session_state["nc_produto"]
    quantidade = int(st.session_state["nc_qtd"])
    custo = Decimal(f"{st.session_state[f'nc_custo_{produto_id}']:.2f}")
    produto = por_produto[produto_id]
    itens = st.session_state["nc_itens"]
    item = {
        "produto_id": produto_id, "produto_codigo": produto["codigo"], "produto_nome": produto["nome"],
        "quantidade": quantidade, "custo_unitario": custo, "subtotal": quantidade * custo,
    }
    posicao = next((n for n, i in enumerate(itens) if i["produto_id"] == produto_id), None)
    if posicao is None:
        itens.append(item)
    else:
        itens[posicao] = item
        st.session_state["nc_aviso"] = f"{produto['nome']} já está na compra: quantidade e custo substituídos."
    st.session_state["nc_qtd"] = 1
    st.session_state.pop(f"nc_custo_{produto_id}", None)


def _remover_da_lista(produto_id: int) -> None:
    st.session_state["nc_itens"] = [i for i in st.session_state["nc_itens"] if i["produto_id"] != produto_id]


def secao_nova_compra(ator, ativos: dict) -> None:
    st.subheader("Nova compra")
    if st.session_state.pop("_nc_limpar", False):
        for chave in [k for k in st.session_state if k.startswith("nc_")]:
            del st.session_state[chave]
    itens = st.session_state.setdefault("nc_itens", [])

    if not ativos:
        st.warning("Cadastre um fornecedor ativo antes de registrar compras.")
        return
    produtos = svc_produtos.listar(ator.id, "", incluir_inativos=False)
    por_produto = {p["id"]: p for p in produtos}
    if not por_produto:
        st.warning("Cadastre produtos ativos para incluí-los na compra.")
        return

    col1, col2 = st.columns(2)
    fornecedor_id = col1.selectbox("Fornecedor", list(ativos), format_func=ativos.get, key="nc_fornecedor")
    vencimento = col2.date_input(
        "Vencimento do pagamento", value=relogio.hoje(), min_value=relogio.hoje(), format="DD/MM/YYYY", key="nc_venc",
    )
    observacao = st.text_input("Observação (opcional)", key="nc_obs")

    st.markdown("**Itens da compra**")
    col_produto, col_qtd, col_custo, col_botao = st.columns([3, 1, 1, 1], vertical_alignment="bottom")
    produto_id = col_produto.selectbox(
        "Produto", list(por_produto), key="nc_produto",
        format_func=lambda i: f"{por_produto[i]['codigo']} — {por_produto[i]['nome']}",
    )
    col_qtd.number_input("Quantidade", min_value=1, step=1, value=1, key="nc_qtd")
    custo_atual = por_produto[produto_id]["custo"]
    col_custo.number_input(
        "Custo unitário (R$)", min_value=0.0, step=0.01, format="%.2f",
        value=float(custo_atual) if custo_atual is not None else 0.0, key=f"nc_custo_{produto_id}",
    )
    col_botao.button("Adicionar item", on_click=_adicionar_item, args=(por_produto,), key="nc_adicionar")
    st.caption("Se o produto já está na compra, a quantidade e o custo são substituídos.")
    aviso = st.session_state.pop("nc_aviso", None)
    if aviso:
        st.info(aviso)

    if itens:
        st.dataframe(tabela_itens(itens, com_codigo=False), hide_index=True, width="stretch")
        st.markdown(f"**Total da compra:** {ui.brl(sum(i['subtotal'] for i in itens))}")
        col_sel, col_rem = st.columns([3, 1], vertical_alignment="bottom")
        por_item = {i["produto_id"]: i for i in itens}
        remover = col_sel.selectbox("Remover item da lista", list(por_item), format_func=lambda i: por_item[i]["produto_nome"], key="nc_remover")
        col_rem.button("Remover item", on_click=_remover_da_lista, args=(remover,), key="nc_remover_botao")
    else:
        st.info("Adicione ao menos um item para abrir a compra.")

    if st.button("Abrir compra", type="primary", disabled=not itens, key="nc_abrir"):
        try:
            nova = svc.criar(
                ator.id, fornecedor_id, vencimento, observacao,
                [(i["produto_id"], i["quantidade"], str(i["custo_unitario"])) for i in itens],
            )
        except (RegraDeNegocio, AcessoNegado) as erro:
            st.error(str(erro))
        else:
            st.session_state["_nc_limpar"] = True
            st.session_state["_aviso"] = f"Compra #{nova['id']} aberta com {len(itens)} item(ns). O estoque só muda quando ela for recebida."
            st.rerun()


# ---- compras registradas

POR_PAGINA = 20
CABECALHO = ("Compra", "Fornecedor", "Situação", "Itens", "Valor", "Vencimento", "Pagamento", "")
LARGURAS = [1, 3, 2, 1, 2, 2, 2, 1.4]


def _abrir(compra_id: int) -> None:
    st.session_state["compra_aberta"] = compra_id


def _mostrar_mais(exibidas: int) -> None:
    st.session_state["compras_exibidas"] = exibidas + POR_PAGINA


def secao_registradas(ator, nomes_fornecedor: dict) -> None:
    st.subheader("Compras registradas")
    col_forn, col_status = st.columns(2)
    filtro_forn = col_forn.selectbox(
        "Fornecedor", [None, *nomes_fornecedor], format_func=lambda i: "Todos" if i is None else nomes_fornecedor[i], key="filtro_forn",
    )
    filtro_status = col_status.selectbox(
        "Situação", [None, *ROTULO_STATUS], format_func=lambda s: "Todas" if s is None else ROTULO_STATUS[s], key="filtro_status",
    )
    lista = svc.listar(ator.id, filtro_forn, filtro_status)
    if not lista:
        st.info("Nenhuma compra encontrada.")
        return

    exibidas = st.session_state.get("compras_exibidas", POR_PAGINA)
    with st.container(key="lista_compras"):
        for coluna, titulo in zip(st.columns(LARGURAS, vertical_alignment="center"), CABECALHO):
            coluna.html(f'<span class="kx-th">{titulo}</span>')
        for c in lista[:exibidas]:
            col = st.columns(LARGURAS, vertical_alignment="center")
            col[0].markdown(f"**#{c['id']}**")
            col[1].write(c["fornecedor_nome"])
            col[2].write(ROTULO_STATUS[c["status"]])
            col[3].write(str(c["qtd_itens"]))
            col[4].write(ui.brl(c["valor"]))
            col[5].write(ui.data_br(c["vencimento"]))
            col[6].write(ROTULO_TITULO[c["titulo_status"]] if c["titulo_status"] else "")
            col[7].button("Abrir", key=f"abrir_compra_{c['id']}", on_click=_abrir, args=(c["id"],), help="Ver itens e ações da compra")
    if len(lista) > exibidas:
        st.button(f"Mostrar mais ({len(lista) - exibidas} restantes)", key="compras_mais", on_click=_mostrar_mais, args=(exibidas,))


# ---- detalhe

def _voltar() -> None:
    st.session_state.pop("compra_aberta", None)


def tela_detalhe(ator, compra_id: int) -> None:
    st.button("← Voltar para a lista", on_click=_voltar, key="voltar")
    try:
        compra = svc.obter(ator.id, compra_id)
    except RegraDeNegocio as erro:
        st.error(str(erro))
        return

    st.subheader(f"Compra #{compra['id']}")
    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("Situação", ROTULO_STATUS[compra["status"]])
    col_b.metric("Fornecedor", compra["fornecedor_nome"])
    col_c.metric("Vencimento", ui.data_br(compra["vencimento"]))
    col_d.metric("Valor", ui.brl(compra["valor"]))
    if compra["observacao"]:
        st.caption(f"Observação: {compra['observacao']}")
    st.caption(f"Aberta por {compra['criado_por_nome']} em {ui.data_br(compra['criado_em'].astimezone(relogio.FUSO))}.")

    itens = compra["itens"]
    st.markdown("**Itens**")
    if itens:
        st.dataframe(tabela_itens(itens), hide_index=True, width="stretch")
    else:
        st.info("A compra não tem itens.")

    if compra["status"] == "recebida":
        titulo = compra["titulo"]
        st.success(
            f"Recebida em {ui.data_br(compra['recebido_em'].astimezone(relogio.FUSO))} por {compra['recebido_por_nome']}. "
            "O estoque foi atualizado."
        )
        if titulo:
            st.markdown(
                f"**Conta a pagar:** {ui.brl(titulo['valor'])} · vence em {ui.data_br(titulo['vencimento'])} · "
                f"situação: **{ROTULO_TITULO[titulo['status']]}**"
            )
            if titulo["status"] == "aberto" and titulo["vencimento"] < relogio.hoje():
                st.error("Esta conta está vencida.")
        return
    if compra["status"] == "cancelada":
        st.warning("Compra cancelada. Não alterou estoque nem financeiro.")
        return

    acoes_do_pedido_aberto(ator, compra_id, itens)


def acoes_do_pedido_aberto(ator, compra_id: int, itens: list[dict]) -> None:
    produtos = svc_produtos.listar(ator.id, "", incluir_inativos=False)
    por_produto = {p["id"]: p for p in produtos}
    st.divider()
    st.markdown("**Adicionar ou alterar item**")
    if not por_produto:
        st.warning("Cadastre produtos ativos para incluí-los na compra.")
    else:
        produto_id = st.selectbox(
            "Produto", list(por_produto), key=f"produto_item_{compra_id}",
            format_func=lambda i: f"{por_produto[i]['codigo']} — {por_produto[i]['nome']}",
        )
        custo_atual = por_produto[produto_id]["custo"]
        with st.form(f"item_{compra_id}_{produto_id}", clear_on_submit=True):
            col1, col2 = st.columns(2)
            quantidade = col1.number_input("Quantidade", min_value=1, step=1, value=1)
            custo = col2.number_input(
                "Custo unitário (R$)", min_value=0.0, step=0.01, format="%.2f",
                value=float(custo_atual) if custo_atual is not None else 0.0,
            )
            if st.form_submit_button("Salvar item"):
                ui.executar(svc.salvar_item, ator.id, compra_id, produto_id, quantidade, f"{custo:.2f}", sucesso="Item salvo.")
        st.caption("Se o produto já está na compra, a quantidade e o custo são substituídos.")

    por_item = {i["produto_id"]: i for i in itens}
    remover = st.selectbox("Remover item", list(por_item), format_func=lambda i: por_item[i]["produto_nome"], key=f"remover_{compra_id}")
    ultimo = len(itens) <= 1
    if st.button("Remover item", disabled=ultimo, key=f"remover_botao_{compra_id}"):
        ui.executar(svc.remover_item, ator.id, compra_id, remover, sucesso="Item removido.")
    if ultimo:
        st.caption("Uma compra aberta não pode ficar sem itens. Para desistir dela, cancele o pedido.")

    st.divider()
    col_receber, col_cancelar = st.columns(2)
    with col_receber:
        st.markdown("**Receber a compra**")
        st.caption("Confirma o recebimento integral. Não há como desfazer: o estoque aumenta e a conta a pagar é criada.")
        confirmar = st.checkbox("Confirmo que a mercadoria chegou", key=f"confirma_receber_{compra_id}")
        if st.button("Receber", type="primary", disabled=not confirmar, key=f"receber_{compra_id}"):
            ui.executar(svc.receber, ator.id, compra_id, sucesso="Compra recebida: estoque atualizado e conta a pagar criada.")
    with col_cancelar:
        st.markdown("**Cancelar o pedido**")
        st.caption("Só pedido aberto. Não altera estoque nem financeiro.")
        confirmar_cancelar = st.checkbox("Confirmo o cancelamento", key=f"confirma_cancelar_{compra_id}")
        if st.button("Cancelar compra", disabled=not confirmar_cancelar, key=f"cancelar_{compra_id}"):
            ui.executar(svc.cancelar, ator.id, compra_id, sucesso="Compra cancelada.")


# ---- página

ator = auth.exigir_acesso(Funcao.COMPRAS)
st.title("Compras")
ui.mostrar_aviso()

if "compra_aberta" in st.session_state:
    tela_detalhe(ator, st.session_state["compra_aberta"])
    st.stop()

st.caption(
    "**Pedido aberto** é o que foi pedido ao fornecedor e ainda não chegou: não altera o estoque nem gera conta a pagar. "
    "Ao **receber**, o estoque aumenta, o custo do produto é atualizado e nasce a conta a pagar."
)

fornecedores = svc_parceiros.listar(ator.id, "fornecedor")
nomes_fornecedor = {f["id"]: f["nome"] for f in fornecedores}
ativos = {f["id"]: f["nome"] for f in fornecedores if f["ativo"]}

secao_nova_compra(ator, ativos)
secao_registradas(ator, nomes_fornecedor)
