"""Vendas (gestor e operador): balcão com busca, carrinho, pagamento e troco; comprovante; histórico e
cancelamento pelo gestor (o histórico é só do gestor); orçamentos e pedidos (não mexem em estoque nem financeiro) convertidos em venda."""
from decimal import Decimal

import pandas as pd
import streamlit as st

from kaxa import auth, relogio, ui
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao, perfil_pode
from kaxa.services import caixa
from kaxa.services import parceiros as svc_parceiros
from kaxa.services import pedidos as svc_pedidos
from kaxa.services import vendas as svc

ROTULO_STATUS = {"concluida": "Concluída", "cancelada": "Cancelada"}
ROTULO_STATUS_PEDIDO = {"aberto": "Aberto", "convertido": "Convertido em venda", "cancelado": "Cancelado"}
ROTULO_TITULO = {"aberto": "A receber", "liquidado": "Recebido", "cancelado": "Cancelado", "estornado": "Estornado"}


def _estado() -> None:
    """Carrinho e chave de idempotência vivem na sessão do navegador. `geracao` renova as chaves dos
    campos depois de cada venda, para o formulário voltar limpo."""
    st.session_state.setdefault("carrinho", {})
    st.session_state.setdefault("chave_venda", svc.nova_chave())
    st.session_state.setdefault("geracao", 0)
    st.session_state.setdefault("carrinho_ped", {})
    st.session_state.setdefault("geracao_ped", 0)
    st.session_state.setdefault("chaves_conv", {})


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
    with st.container(border=True):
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
        st.html(f'<div class="kx-cupom-total"><span>Total</span><b>{ui.brl(venda["total"])}</b></div>')
        linhas = [f"**Pagamento:** {svc.ROTULO_MEIO[pagamento['meio']]}"]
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
    with st.container(key="busca_pdv"):
        st.markdown("##### Buscar produto")
        termo = st.text_input(
            "Nome, código ou código de barras", key=_k("busca"), placeholder="Bipe o código de barras ou digite o nome",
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
            col_preco.html(f'<span class="kx-preco">{ui.brl(produto["preco_venda"])}</span>')
            if produto["saldo"]:
                col_saldo.write(f"{produto['saldo']} un.")
            else:
                col_saldo.html('<span class="kx-sem-estoque">Sem estoque</span>')
            col_botao.button(
                "Adicionar", key=_k(f"add_{produto['id']}"), on_click=_adicionar, args=(produto,), disabled=produto["saldo"] <= 0,
            )


VAZIO_CARRINHO = (
    '<div class="kx-vazio"><span style="font-size:2rem">🛒</span><b>Carrinho vazio</b>'
    "<span>Bipe um produto ou busque pelo nome para começar a venda.</span></div>"
)


def secao_carrinho() -> Decimal:
    carrinho = st.session_state["carrinho"]
    total = Decimal("0")
    with st.container(key="carrinho_pdv"):
        st.markdown("##### Itens da venda")
        if not carrinho:
            st.html(VAZIO_CARRINHO)
            return total
        st.html('<div class="kx-cab-carrinho"><span>Produto</span><span>Qtd</span><span>Subtotal</span><span></span></div>')
        for produto_id, item in list(carrinho.items()):
            produto = item["produto"]
            col_nome, col_qtd, col_sub, col_botao = st.columns([4, 2, 2, 1], vertical_alignment="center")
            col_nome.write(f"{produto['nome']}  \n:gray[cód. {produto['codigo']} · {ui.brl(produto['preco_venda'])} cada]")
            item["quantidade"] = int(col_qtd.number_input(
                "Quantidade", min_value=1, max_value=1_000_000, step=1, value=item["quantidade"],
                key=_k(f"qtd_{produto_id}"), label_visibility="collapsed",
            ))
            subtotal = item["quantidade"] * produto["preco_venda"]
            total += subtotal
            col_sub.html(f'<span class="kx-preco">{ui.brl(subtotal)}</span>')
            col_botao.button("✕", key=_k(f"del_{produto_id}"), on_click=_remover, args=(produto_id,), help="Remover do carrinho")
            if item["quantidade"] > produto["saldo"]:
                st.warning(f"{produto['nome']}: o saldo visto na busca era {produto['saldo']}. O servidor confere no fechamento.")
    return total


def painel_total(total: Decimal) -> None:
    """O 'visor' do caixa: total em destaque e a contagem de itens."""
    carrinho = st.session_state["carrinho"]
    unidades = sum(item["quantidade"] for item in carrinho.values())
    with st.container(key="total_pdv"):
        st.metric("Total", ui.brl(total))
        st.html(f'<div class="kx-resumo"><b>{len(carrinho)}</b> produto(s) · <b>{unidades}</b> unidade(s)</div>')


def secao_pagamento(ator, sessao: dict, total: Decimal) -> None:
    if not st.session_state["carrinho"]:
        return
    with st.container(key="pagamento_pdv"):
        _formulario_pagamento(ator, sessao, total)


def _formulario_pagamento(ator, sessao: dict, total: Decimal) -> None:
    st.markdown("##### Pagamento")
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
                with st.container(key="troco_pdv"):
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
    col_itens, col_caixa = st.columns([3, 2], gap="large")
    with col_itens:
        secao_busca(ator)
        total = secao_carrinho()
    with col_caixa:
        painel_total(total)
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
    if not perfil_pode(ator.perfil, Funcao.HISTORICO_VENDAS):
        st.caption("Aqui aparecem só as vendas que você fez.")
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


# ---- orçamentos e pedidos

ABA_PEDIDOS = "Orçamentos e pedidos"


def _voltar_para_pedidos() -> None:
    """A página recarrega depois de cada ação; sem isto o Streamlit volta para a primeira aba."""
    st.session_state["_aba_destino"] = ABA_PEDIDOS


def _kp(nome: str) -> str:
    return f"ped_{nome}_{st.session_state['geracao_ped']}"


def _adicionar_ped(produto: dict) -> None:
    carrinho = st.session_state["carrinho_ped"]
    item = carrinho.get(produto["id"])
    quantidade = (item["quantidade"] if item else 0) + 1
    carrinho[produto["id"]] = {"produto": produto, "quantidade": quantidade}
    st.session_state[_kp(f"qtd_{produto['id']}")] = quantidade


def _remover_ped(produto_id: int) -> None:
    st.session_state["carrinho_ped"].pop(produto_id, None)
    st.session_state.pop(_kp(f"qtd_{produto_id}"), None)


def _novo_documento() -> None:
    st.session_state["carrinho_ped"] = {}
    st.session_state["geracao_ped"] += 1


def _secao_novo_documento(ator) -> None:
    with st.container(key="novo_documento"):
        _corpo_novo_documento(ator)


def _corpo_novo_documento(ator) -> None:
    """Monta o documento: produtos, tipo, cliente e observação. O preço cotado é o do cadastro agora e fica
    congelado no documento. O serviço não toca em estoque, gaveta nem financeiro."""
    st.markdown("**Novo orçamento ou pedido**")
    termo = st.text_input(
        "Buscar produto por nome, código ou código de barras", key=_kp("busca"), placeholder="Digite e tecle Enter",
    )
    if termo.strip():
        achados = svc.buscar_produtos(ator.id, termo)
        if not achados:
            st.info("Nenhum produto ativo encontrado.")
        for produto in achados:
            col_nome, col_preco, col_botao = st.columns([5, 2, 2], vertical_alignment="center")
            col_nome.write(f"{produto['nome']}  \n:gray[código {produto['codigo']}]")
            col_preco.write(ui.brl(produto["preco_venda"]))
            col_botao.button("Adicionar", key=_kp(f"add_{produto['id']}"), on_click=_adicionar_ped, args=(produto,))

    carrinho = st.session_state["carrinho_ped"]
    if not carrinho:
        st.info("Nenhum item. Busque um produto para começar.")
        return
    total = Decimal("0")
    for produto_id, item in list(carrinho.items()):
        produto = item["produto"]
        col_nome, col_qtd, col_sub, col_botao = st.columns([4, 2, 2, 1], vertical_alignment="center")
        col_nome.write(f"{produto['nome']}  \n:gray[{ui.brl(produto['preco_venda'])} cada]")
        item["quantidade"] = int(col_qtd.number_input(
            "Quantidade", min_value=1, max_value=1_000_000, step=1, value=item["quantidade"],
            key=_kp(f"qtd_{produto_id}"), label_visibility="collapsed",
        ))
        subtotal = item["quantidade"] * produto["preco_venda"]
        total += subtotal
        col_sub.write(ui.brl(subtotal))
        col_botao.button("✕", key=_kp(f"del_{produto_id}"), on_click=_remover_ped, args=(produto_id,), help="Remover")
    st.metric("Total cotado", ui.brl(total))

    tipo = st.radio(
        "Tipo", svc_pedidos.TIPOS, format_func=svc_pedidos.ROTULO_TIPO.get, horizontal=True, key=_kp("tipo"),
    )
    busca_cliente = st.text_input("Cliente (opcional): buscar por nome ou documento", key=_kp("busca_cliente"))
    cliente_id = None
    if busca_cliente.strip():
        clientes = svc_parceiros.buscar_clientes_para_venda(ator.id, busca_cliente)
        if clientes:
            escolhido = st.selectbox(
                "Cliente", clientes, format_func=lambda c: c["nome"], index=None, key=_kp("cliente"),
                placeholder="Escolha o cliente",
            )
            cliente_id = escolhido["id"] if escolhido else None
        else:
            st.caption("Nenhum cliente ativo encontrado.")
    observacao = st.text_input("Observação (opcional)", key=_kp("obs"), max_chars=300)
    st.caption("Não baixa estoque, não mexe na gaveta e não gera título: isso só acontece ao converter em venda.")
    if st.button(f"Criar {svc_pedidos.ROTULO_TIPO[tipo].lower()}", type="primary", key=_kp("criar")):
        itens = [(pid, item["quantidade"]) for pid, item in carrinho.items()]
        try:
            documento = svc_pedidos.criar(ator.id, tipo, itens, cliente_id, observacao)
        except (RegraDeNegocio, AcessoNegado) as erro:
            st.error(str(erro))
            return
        _novo_documento()
        _voltar_para_pedidos()
        st.session_state["_aviso"] = f"{svc_pedidos.ROTULO_TIPO[tipo]} #{documento['id']} criado."
        st.rerun()


def _converter(ator, documento: dict, sessao: dict | None) -> None:
    """Converte pela finalização do PDV, no caixa aberto. A chave de idempotência é uma por documento e só
    sai da sessão depois do sucesso: reenviar não duplica a venda."""
    st.markdown("**Converter em venda**")
    if sessao is None:
        st.warning("O caixa está fechado. Abra o caixa no menu Caixa para converter em venda.")
        return
    pid = documento["id"]
    meio = st.radio(
        "Meio de pagamento", svc.MEIOS, format_func=svc.ROTULO_MEIO.get, horizontal=True, key=f"conv_meio_{pid}",
        label_visibility="collapsed",
    )
    recebido = None
    referencia = None
    pode = True
    if meio == "dinheiro":
        recebido = st.number_input(
            "Valor recebido (R$)", min_value=0.0, step=0.01, format="%.2f", value=None, key=f"conv_recebido_{pid}",
        )
        if recebido is None:
            pode = False
        else:
            troco = Decimal(f"{recebido:.2f}") - documento["total"]
            if troco < 0:
                st.warning(f"Faltam {ui.brl(-troco)}.")
                pode = False
            else:
                st.metric("Troco", ui.brl(troco))
    else:
        referencia = st.text_input(
            "Referência (opcional)", key=f"conv_ref_{pid}", max_chars=60,
            placeholder="NSU do cartão ou identificação do Pix",
        )
    st.caption("Os preços cotados no documento valem na venda, mesmo que o cadastro tenha mudado. O estoque é conferido agora.")
    if st.button("Converter em venda", type="primary", disabled=not pode, key=f"conv_{pid}"):
        chave = st.session_state["chaves_conv"].setdefault(pid, svc.nova_chave())
        try:
            venda = svc_pedidos.converter(
                ator.id, pid, sessao["id"], meio, chave, f"{recebido:.2f}" if recebido is not None else None, referencia,
            )
        except (RegraDeNegocio, AcessoNegado) as erro:
            st.error(str(erro))  # a chave fica: tentar de novo não duplica nada
            return
        st.session_state["chaves_conv"].pop(pid, None)
        st.session_state["venda_convertida"] = venda["id"]
        _voltar_para_pedidos()
        st.rerun()


def _detalhe_documento(ator, pedido_id: int) -> None:
    documento = svc_pedidos.obter(ator.id, pedido_id)
    rotulo = svc_pedidos.ROTULO_TIPO[documento["tipo"]]
    st.markdown(f"##### {rotulo} #{documento['id']} · {ROTULO_STATUS_PEDIDO[documento['status']]}")
    st.caption(
        f"Criado em {ui.data_hora_br(documento['criado_em'])} por {documento['criado_por_nome']}"
        + (f" · Cliente: {documento['cliente_nome']}" if documento["cliente_nome"] else "")
    )
    if documento["observacao"]:
        st.write(f"Observação: {documento['observacao']}")
    st.dataframe(
        pd.DataFrame({
            "Produto": [i["produto_nome"] for i in documento["itens"]],
            "Qtd": [i["quantidade"] for i in documento["itens"]],
            "Preço cotado": [ui.brl(i["preco_unitario"]) for i in documento["itens"]],
            "Subtotal": [ui.brl(i["subtotal"]) for i in documento["itens"]],
        }),
        hide_index=True,
        width="stretch",
    )
    st.metric("Total cotado", ui.brl(documento["total"]))

    if documento["status"] == "convertido":
        st.success(f"Convertido na venda #{documento['venda_id']}.")
        try:
            comprovante(svc.obter(ator.id, documento["venda_id"]))
        except AcessoNegado:
            pass  # o operador só abre comprovante de venda feita por ele; a venda pode ter sido de um gestor
    elif documento["status"] == "cancelado":
        st.info(f"Cancelado em {ui.data_hora_br(documento['atualizado_em'])}.")
    else:
        _converter(ator, documento, caixa.sessao_atual(ator.id))
        st.divider()
        if st.button(f"Cancelar {rotulo.lower()}", key=f"cancelar_ped_{pedido_id}"):
            _voltar_para_pedidos()
            ui.executar(svc_pedidos.cancelar, ator.id, pedido_id, sucesso=f"{rotulo} #{pedido_id} cancelado.")


def aba_pedidos(ator) -> None:
    convertida = st.session_state.get("venda_convertida")
    if convertida:
        st.success("Convertido em venda.")
        comprovante(svc.obter(ator.id, convertida))
        if st.button("Fechar comprovante", key="fechar_conversao"):
            st.session_state.pop("venda_convertida")
            _voltar_para_pedidos()
            st.rerun()
        st.divider()
    _secao_novo_documento(ator)
    st.divider()

    st.markdown("**Orçamentos e pedidos**" if perfil_pode(ator.perfil, Funcao.HISTORICO_VENDAS) else "**Meus orçamentos e pedidos**")
    col_a, col_b = st.columns(2)
    situacao = col_a.selectbox(
        "Situação", [None, *svc_pedidos.STATUS], index=1, key="ped_filtro_situacao",
        format_func=lambda s: "Todas" if s is None else ROTULO_STATUS_PEDIDO[s],
    )
    tipo = col_b.selectbox(
        "Tipo", [None, *svc_pedidos.TIPOS], key="ped_filtro_tipo",
        format_func=lambda t: "Todos" if t is None else svc_pedidos.ROTULO_TIPO[t],
    )
    try:
        documentos = svc_pedidos.listar(ator.id, situacao, tipo)
    except RegraDeNegocio as erro:
        st.error(str(erro))
        return
    if not documentos:
        st.info("Nenhum orçamento ou pedido com esse filtro.")
        return
    st.dataframe(
        pd.DataFrame({
            "Nº": [f"#{d['id']}" for d in documentos],
            "Tipo": [svc_pedidos.ROTULO_TIPO[d["tipo"]] for d in documentos],
            "Situação": [ROTULO_STATUS_PEDIDO[d["status"]] for d in documentos],
            "Criado em": [ui.data_hora_br(d["criado_em"]) for d in documentos],
            "Cliente": [d["cliente_nome"] or "" for d in documentos],
            "Itens": [d["qtd_itens"] for d in documentos],
            "Total": [ui.brl(d["total"]) for d in documentos],
        }),
        hide_index=True,
        width="stretch",
    )
    escolhido = st.selectbox(
        "Abrir documento", documentos, index=None, placeholder="Escolha um orçamento ou pedido", key="ped_escolhido",
        format_func=lambda d: f"{svc_pedidos.ROTULO_TIPO[d['tipo']]} #{d['id']} · {ui.data_hora_br(d['criado_em'])} · {ui.brl(d['total'])}",
    )
    if escolhido:
        _detalhe_documento(ator, escolhido["id"])


# ---- página

ator = auth.exigir_acesso(Funcao.VENDA)
st.title("Vendas")
ui.mostrar_aviso()
_estado()

# O histórico mostra as vendas de todos para o gestor e só as próprias para o operador (filtro no serviço).
abas = ["Vender", "Histórico", ABA_PEDIDOS]
tabs = dict(zip(abas, st.tabs(abas, default=st.session_state.pop("_aba_destino", None))))
with tabs["Vender"]:
    aba_vender(ator)
with tabs["Histórico"]:
    aba_historico(ator)
with tabs[ABA_PEDIDOS]:
    aba_pedidos(ator)
