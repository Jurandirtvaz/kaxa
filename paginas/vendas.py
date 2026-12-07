"""Vendas (gestor e operador): balcão com busca, carrinho, pagamento e troco; comprovante; histórico e
cancelamento pelo gestor."""
from decimal import Decimal

import pandas as pd
import streamlit as st

from kaxa import auth, relogio, ui
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao, perfil_pode
from kaxa.services import caixa
from kaxa.services import parceiros as svc_parceiros
from kaxa.services import vendas as svc

ROTULO_STATUS = {"concluida": "Concluída", "cancelada": "Cancelada"}
ROTULO_TITULO = {"aberto": "A receber", "liquidado": "Recebido", "cancelado": "Cancelado", "estornado": "Estornado"}


def _estado() -> None:
    """Carrinho e chave de idempotência vivem na sessão do navegador. `geracao` renova as chaves dos
    campos depois de cada venda, para o formulário voltar limpo."""
    st.session_state.setdefault("carrinho", {})
    st.session_state.setdefault("chave_venda", svc.nova_chave())
    st.session_state.setdefault("geracao", 0)


def _k(nome: str) -> str:
    return f"{nome}_{st.session_state['geracao']}"


def _nova_venda() -> None:
    st.session_state["carrinho"] = {}
    st.session_state["chave_venda"] = svc.nova_chave()
    st.session_state["geracao"] += 1


# ---- comprovante

def comprovante(venda: dict) -> None:
    """Comprovante operacional, sem valor fiscal."""
    pagamento = venda["pagamento"]
    st.markdown(f"##### Venda #{venda['id']} · {ROTULO_STATUS[venda['status']]}")
    st.caption(f"{ui.data_hora_br(venda['concluida_em'])} · Atendente: {venda['vendedor_nome']}"
               + (f" · Cliente: {venda['cliente_nome']}" if venda["cliente_nome"] else ""))
    st.dataframe(
        pd.DataFrame({
            "Produto": [i["produto_nome"] for i in venda["itens"]],
            "Qtd": [i["quantidade"] for i in venda["itens"]],
            "Preço": [ui.brl(i["preco_unitario"]) for i in venda["itens"]],
            "Subtotal": [ui.brl(i["subtotal"]) for i in venda["itens"]],
        }),
        hide_index=True,
        width="stretch",
    )
    linhas = [f"**Total:** {ui.brl(venda['total'])}", f"**Pagamento:** {svc.ROTULO_MEIO[pagamento['meio']]}"]
    if pagamento["meio"] == "dinheiro":
        linhas += [f"**Recebido:** {ui.brl(pagamento['valor_recebido'])}", f"**Troco:** {ui.brl(pagamento['troco'])}"]
    if pagamento["referencia"]:
        linhas.append(f"**Referência:** {pagamento['referencia']}")
    if venda["titulo"]:
        linhas.append(f"**Financeiro:** {ROTULO_TITULO[venda['titulo']['status']]}")
    st.markdown("  \n".join(linhas))
    cancelamento = venda["cancelamento"]
    if cancelamento:
        st.warning(
            f"Cancelada em {ui.data_hora_br(cancelamento['cancelado_em'])} por {cancelamento['cancelado_por_nome']}. "
            f"Motivo: {cancelamento['motivo']}"
        )
    st.caption("Comprovante operacional, sem valor fiscal.")


# ---- balcão

def _adicionar(produto: dict) -> None:
    carrinho = st.session_state["carrinho"]
    item = carrinho.get(produto["id"])
    quantidade = (item["quantidade"] if item else 0) + 1
    carrinho[produto["id"]] = {"produto": produto, "quantidade": quantidade}
    st.session_state[_k(f"qtd_{produto['id']}")] = quantidade


def _remover(produto_id: int) -> None:
    st.session_state["carrinho"].pop(produto_id, None)
    st.session_state.pop(_k(f"qtd_{produto_id}"), None)


def _ler_codigo(ator_id: int) -> None:
    """Leitor de código de barras: código inteiro com um único produto já entra no carrinho e limpa a busca."""
    termo = st.session_state.get(_k("busca"), "").strip()
    if not termo:
        return
    achados = svc.buscar_produtos(ator_id, termo)
    if len(achados) == 1 and termo in (achados[0]["codigo_barras"], achados[0]["codigo"]) and achados[0]["saldo"] > 0:
        _adicionar(achados[0])
        st.session_state[_k("busca")] = ""


def secao_busca(ator) -> None:
    st.markdown("**Buscar produto**")
    termo = st.text_input(
        "Nome, código ou código de barras", key=_k("busca"), placeholder="Digite e tecle Enter",
        label_visibility="collapsed", on_change=_ler_codigo, args=(ator.id,),
    )
    if not termo.strip():
        return
    achados = svc.buscar_produtos(ator.id, termo)
    if not achados:
        st.info("Nenhum produto ativo encontrado.")
        return
    for produto in achados:
        col_nome, col_preco, col_saldo, col_botao = st.columns([4, 2, 2, 2], vertical_alignment="center")
        col_nome.write(f"{produto['nome']}  \n:gray[código {produto['codigo']}]")
        col_preco.write(ui.brl(produto["preco_venda"]))
        col_saldo.write(f"{produto['saldo']} em estoque" if produto["saldo"] else ":red[Sem estoque]")
        col_botao.button("Adicionar", key=_k(f"add_{produto['id']}"), on_click=_adicionar, args=(produto,), disabled=produto["saldo"] <= 0)


def secao_carrinho() -> Decimal:
    carrinho = st.session_state["carrinho"]
    st.markdown("**Carrinho**")
    if not carrinho:
        st.info("O carrinho está vazio. Busque um produto para começar.")
        return Decimal("0")
    total = Decimal("0")
    for produto_id, item in list(carrinho.items()):
        produto = item["produto"]
        col_nome, col_qtd, col_sub, col_botao = st.columns([4, 2, 2, 1], vertical_alignment="center")
        col_nome.write(f"{produto['nome']}  \n:gray[{ui.brl(produto['preco_venda'])} cada]")
        item["quantidade"] = int(col_qtd.number_input(
            "Quantidade", min_value=1, max_value=1_000_000, step=1, value=item["quantidade"],
            key=_k(f"qtd_{produto_id}"), label_visibility="collapsed",
        ))
        subtotal = item["quantidade"] * produto["preco_venda"]
        total += subtotal
        col_sub.write(ui.brl(subtotal))
        col_botao.button("✕", key=_k(f"del_{produto_id}"), on_click=_remover, args=(produto_id,), help="Remover do carrinho")
        if item["quantidade"] > produto["saldo"]:
            st.warning(f"{produto['nome']}: o saldo visto na busca era {produto['saldo']}. O servidor confere no fechamento.")
    st.metric("Total", ui.brl(total))
    return total


def secao_pagamento(ator, sessao: dict, total: Decimal) -> None:
    if not st.session_state["carrinho"]:
        return
    st.markdown("**Pagamento**")
    meio = st.radio(
        "Meio de pagamento", svc.MEIOS, format_func=svc.ROTULO_MEIO.get, horizontal=True, key=_k("meio"),
        label_visibility="collapsed",
    )
    recebido = None
    pode = True
    if meio == "dinheiro":
        recebido = st.number_input("Valor recebido (R$)", min_value=0.0, step=0.01, format="%.2f", value=None, key=_k("recebido"))
        if recebido is None:
            pode = False
        else:
            troco = Decimal(f"{recebido:.2f}") - total
            if troco < 0:
                st.warning(f"Faltam {ui.brl(-troco)}.")
                pode = False
            else:
                st.metric("Troco", ui.brl(troco))
    referencia = st.text_input(
        "Referência (opcional)", key=_k("ref"), max_chars=60,
        placeholder="NSU do cartão ou identificação do Pix" if meio != "dinheiro" else "",
    ) if meio != "dinheiro" else None

    busca_cliente = st.text_input("Cliente (opcional): buscar por nome ou documento", key=_k("busca_cliente"))
    cliente_id = None
    if busca_cliente.strip():
        clientes = svc_parceiros.buscar_clientes_para_venda(ator.id, busca_cliente)
        if clientes:
            escolhido = st.selectbox(
                "Cliente", clientes, format_func=lambda c: c["nome"], index=None, key=_k("cliente"),
                placeholder="Escolha o cliente",
            )
            cliente_id = escolhido["id"] if escolhido else None
        else:
            st.caption("Nenhum cliente ativo encontrado.")

    if meio == "cartao":
        st.caption("Cartão fica a receber até a liquidação manual no financeiro.")
    if st.button("Finalizar venda", type="primary", disabled=not pode, key=_k("finalizar")):
        _finalizar(ator, sessao, meio, recebido, referencia, cliente_id)


def _finalizar(ator, sessao: dict, meio: str, recebido, referencia, cliente_id) -> None:
    itens = [(pid, item["quantidade"]) for pid, item in st.session_state["carrinho"].items()]
    try:
        venda = svc.finalizar(
            ator.id, sessao["id"], itens, meio, st.session_state["chave_venda"],
            f"{recebido:.2f}" if recebido is not None else None, referencia, cliente_id,
        )
    except (RegraDeNegocio, AcessoNegado) as erro:
        st.error(str(erro))  # carrinho e chave ficam: tentar de novo não duplica nada
        return
    st.session_state["ultima_venda"] = venda["id"]
    _nova_venda()
    st.rerun()


def aba_vender(ator) -> None:
    sessao = caixa.sessao_atual(ator.id)
    if sessao is None:
        st.warning("O caixa está fechado. Abra o caixa no menu Caixa para vender.")
        return
    ultima = st.session_state.get("ultima_venda")
    if ultima:
        st.success("Venda concluída.")
        comprovante(svc.obter(ator.id, ultima))
        if st.button("Nova venda", key="nova_venda"):
            st.session_state.pop("ultima_venda")
            st.rerun()
        st.divider()
    secao_busca(ator)
    total = secao_carrinho()
    secao_pagamento(ator, sessao, total)


# ---- histórico

def _cancelar(ator, venda: dict, sessao: dict | None) -> None:
    if venda["status"] != "concluida":
        return
    if sessao is None or sessao["id"] != venda["sessao_id"]:
        st.info("Só é possível cancelar durante o turno de caixa em que a venda ocorreu.")
        return
    recebida = venda["titulo"] is not None and venda["titulo"]["status"] == "liquidado"
    with st.form(f"cancelar_{venda['id']}"):
        st.markdown("**Cancelar venda**")
        motivo = st.text_input("Motivo (obrigatório)")
        reembolso = False
        if recebida:
            reembolso = st.checkbox(f"Confirmo que {ui.brl(venda['total'])} foi devolvido ao cliente")
        if st.form_submit_button("Cancelar venda"):
            ui.executar(svc.cancelar, ator.id, venda["id"], motivo, reembolso, sucesso=f"Venda #{venda['id']} cancelada.")


def aba_historico(ator) -> None:
    hoje = relogio.hoje()
    col_a, col_b, col_c = st.columns(3)
    inicio = col_a.date_input("De", value=hoje, key="hist_inicio")
    fim = col_b.date_input("Até", value=hoje, key="hist_fim")
    situacao = col_c.selectbox("Situação", [None, *svc.STATUS], format_func=lambda s: "Todas" if s is None else ROTULO_STATUS[s])
    try:
        vendas = svc.listar(ator.id, inicio, fim, status=situacao)
    except RegraDeNegocio as erro:
        st.error(str(erro))
        return
    if not vendas:
        st.info("Nenhuma venda no período.")
        return
    concluidas = [v for v in vendas if v["status"] == "concluida"]
    col_1, col_2 = st.columns(2)
    col_1.metric("Vendas concluídas", len(concluidas))
    col_2.metric("Valor", ui.brl(sum((v["total"] for v in concluidas), Decimal("0"))))
    st.dataframe(
        pd.DataFrame({
            "Venda": [f"#{v['id']}" for v in vendas],
            "Data": [ui.data_hora_br(v["concluida_em"]) for v in vendas],
            "Situação": [ROTULO_STATUS[v["status"]] for v in vendas],
            "Total": [ui.brl(v["total"]) for v in vendas],
            "Pagamento": [svc.ROTULO_MEIO[v["meio"]] for v in vendas],
            "Cliente": [v["cliente_nome"] or "" for v in vendas],
            "Atendente": [v["vendedor_nome"] for v in vendas],
        }),
        hide_index=True,
        width="stretch",
    )
    escolhida = st.selectbox(
        "Ver comprovante", vendas, index=None, placeholder="Escolha uma venda",
        format_func=lambda v: f"#{v['id']} · {ui.data_hora_br(v['concluida_em'])} · {ui.brl(v['total'])}",
    )
    if escolhida:
        venda = svc.obter(ator.id, escolhida["id"])
        comprovante(venda)
        if perfil_pode(ator.perfil, Funcao.CANCELAR_VENDA):
            _cancelar(ator, venda, caixa.sessao_atual(ator.id))


# ---- página

ator = auth.exigir_acesso(Funcao.VENDA)
st.title("Vendas")
ui.mostrar_aviso()
_estado()

tab_vender, tab_historico = st.tabs(["Vender", "Histórico"])
with tab_vender:
    aba_vender(ator)
with tab_historico:
    aba_historico(ator)
