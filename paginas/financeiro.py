"""Financeiro (só gestor): painel a pagar e a receber, pendências e baixa, fluxo realizado, lançamento avulso,
categorias e a conferência da gaveta, que é separada do fluxo."""
from datetime import timedelta

import pandas as pd
import streamlit as st

from kaxa import auth, relogio, ui
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.services import caixa as svc_caixa
from kaxa.services import financeiro as svc
from kaxa.services import parceiros as svc_parceiros

ROTULO_TIPO = {"pagar": "A pagar", "receber": "A receber"}
ROTULO_STATUS = {"aberto": "Em aberto", "liquidado": "Liquidado", "cancelado": "Cancelado", "estornado": "Estornado"}
ROTULO_ORIGEM = {"compra": "Compra", "venda": "Venda", "avulso": "Avulso"}
ROTULO_EVENTO = {"baixa": "Baixa", "estorno": "Estorno"}
SECOES = ["Painel", "Pendências e baixa", "Fluxo realizado", "Lançamento avulso", "Categorias", "Gaveta"]


def _origem(t: dict) -> str:
    if t["compra_id"]:
        return f"Compra #{t['compra_id']}"
    if t["venda_id"]:
        return f"Venda #{t['venda_id']}"
    return "Avulso"


def _parceiro(t: dict) -> str:
    return t.get("fornecedor_nome") or t.get("cliente_nome") or ""


# ---- painel

def _bloco_total(coluna, titulo: str, dados: dict) -> None:
    coluna.metric(titulo, ui.brl(dados["total"]), help=f"{dados['qtd']} título(s) em aberto")
    if dados["qtd_vencidos"]:
        coluna.error(f"Vencido: {ui.brl(dados['vencido'])} em {dados['qtd_vencidos']} título(s).")
    else:
        coluna.caption("Nada vencido.")


def _tabela_parceiros(linhas: list[dict], rotulo: str) -> None:
    if not linhas:
        st.caption("Nada em aberto.")
        return
    st.dataframe(
        pd.DataFrame({
            rotulo: [l["nome"] for l in linhas],
            "Títulos": [l["qtd"] for l in linhas],
            "Total": [ui.brl(l["total"]) for l in linhas],
            "Vencido": [ui.brl(l["vencido"]) if l["vencido"] else "" for l in linhas],
            "Próximo vencimento": [ui.data_br(l["proximo_vencimento"]) for l in linhas],
        }),
        hide_index=True,
        width="stretch",
    )


def secao_painel(ator) -> None:
    p = svc.painel(ator.id)
    col_pagar, col_receber = st.columns(2)
    _bloco_total(col_pagar, "Total a pagar", p["pagar"])
    _bloco_total(col_receber, "Total a receber", p["receber"])
    st.caption(f"Posição em {ui.data_br(p['hoje'])}. Só entra aqui o que já foi recebido da compra ou vendido.")

    pedidos = p["pedidos_abertos"]
    if pedidos["qtd"]:
        st.info(
            f"**Pedidos em aberto (ainda não recebidos):** {pedidos['qtd']} pedido(s), {ui.brl(pedidos['valor'])}. "
            "Não é dívida até o recebimento da mercadoria."
        )

    st.subheader("A pagar por fornecedor")
    _tabela_parceiros(p["por_fornecedor"], "Fornecedor")
    st.subheader("A receber por cliente")
    _tabela_parceiros(p["por_cliente"], "Cliente")


# ---- pendências e baixa

def _trilha(titulo: dict) -> None:
    st.markdown("**Trilha do título**")
    st.dataframe(
        pd.DataFrame({
            "Quando": [ui.data_hora_br(b["ocorrido_em"]) for b in titulo["baixas"]],
            "Evento": [ROTULO_EVENTO[b["tipo"]] for b in titulo["baixas"]],
            "Valor": [ui.brl(b["valor"]) for b in titulo["baixas"]],
            "Registrado por": [b["registrado_por_nome"] for b in titulo["baixas"]],
            "Observação": [b["observacao"] or "" for b in titulo["baixas"]],
            "Estorno de venda": [
                f"Cancelamento #{b['venda_cancelamento_id']}" if b["venda_cancelamento_id"] else "" for b in titulo["baixas"]
            ],
        }),
        hide_index=True,
        width="stretch",
    )


def _detalhe(ator, titulo_id: int) -> None:
    try:
        t = svc.obter_titulo(ator.id, titulo_id)
    except RegraDeNegocio as erro:
        st.error(str(erro))
        return
    st.subheader(f"Título #{t['id']} — {t['descricao']}")
    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric(ROTULO_TIPO[t["tipo"]], ui.brl(t["valor"]))
    col_b.metric("Situação", ROTULO_STATUS[t["status"]])
    col_c.metric("Vencimento", ui.data_br(t["vencimento"]))
    col_d.metric("Origem", _origem(t))
    st.caption(f"Categoria: {t['categoria_nome']}" + (f" · {_parceiro(t)}" if _parceiro(t) else ""))
    if t["vencido"]:
        st.error("Título vencido.")
    if t["baixas"]:
        _trilha(t)

    if t["status"] != "aberto":
        return
    st.markdown("**Dar baixa**")
    verbo = "pagamento" if t["tipo"] == "pagar" else "recebimento"
    observacao = st.text_input("Observação (opcional)", key=f"obs_baixa_{t['id']}")
    st.caption(f"Registra o {verbo} integral de {ui.brl(t['valor'])} agora. Não há como desfazer a baixa.")
    confirmar = st.checkbox(f"Confirmo o {verbo}", key=f"confirma_baixa_{t['id']}")
    if st.button("Confirmar baixa", type="primary", disabled=not confirmar, key=f"baixa_{t['id']}"):
        ui.executar(svc.quitar, ator.id, t["id"], observacao, sucesso=f"{verbo.capitalize()} registrado.")
    if t["origem"] == "avulso":
        confirmar_cancel = st.checkbox("Confirmo o cancelamento do lançamento", key=f"confirma_cancel_{t['id']}")
        if st.button("Cancelar lançamento", disabled=not confirmar_cancel, key=f"cancel_{t['id']}"):
            ui.executar(svc.cancelar_avulso, ator.id, t["id"], sucesso="Lançamento cancelado.")


POR_PAGINA = 20
CABECALHO = ("Título", "Tipo", "Descrição", "Parceiro", "Origem", "Valor", "Vencimento", "Situação", "")
LARGURAS = [1, 1.6, 2.8, 2.3, 1.8, 1.6, 1.7, 1.6, 1.4]


def _abrir_titulo(titulo_id: int) -> None:
    st.session_state["titulo_aberto"] = titulo_id


def _voltar_titulo() -> None:
    st.session_state.pop("titulo_aberto", None)


def _mostrar_mais(exibidos: int) -> None:
    st.session_state["titulos_exibidos"] = exibidos + POR_PAGINA


def secao_pendencias(ator) -> None:
    if "titulo_aberto" in st.session_state:
        st.button("← Voltar para a lista", on_click=_voltar_titulo, key="fin_voltar")
        _detalhe(ator, st.session_state["titulo_aberto"])
        return
    col_tipo, col_status, col_venc = st.columns([1, 1, 1], vertical_alignment="bottom")
    tipo = col_tipo.selectbox("Tipo", [None, *ROTULO_TIPO], format_func=lambda t: "Todos" if t is None else ROTULO_TIPO[t], key="f_tipo")
    status = col_status.selectbox(
        "Situação", ["aberto", None, *[s for s in ROTULO_STATUS if s != "aberto"]],
        format_func=lambda s: "Todas" if s is None else ROTULO_STATUS[s], key="f_status",
    )
    vencidos = col_venc.checkbox("Só vencidos", key="f_vencidos")
    titulos = svc.listar_titulos(ator.id, tipo, status, so_vencidos=vencidos)
    if not titulos:
        st.info("Nenhum título encontrado.")
        return
    exibidos = st.session_state.get("titulos_exibidos", POR_PAGINA)
    with st.container(key="lista_titulos"):
        for coluna, titulo in zip(st.columns(LARGURAS, vertical_alignment="center"), CABECALHO):
            coluna.html(f'<span class="kx-th">{titulo}</span>')
        for t in titulos[:exibidos]:
            col = st.columns(LARGURAS, vertical_alignment="center")
            col[0].markdown(f"**#{t['id']}**")
            col[1].html(f'<span class="kx-nowrap">{ROTULO_TIPO[t["tipo"]]}</span>')
            col[2].write(t["descricao"])
            col[3].write(_parceiro(t))
            col[4].write(_origem(t))
            col[5].write(ui.brl(t["valor"]))
            col[6].write(ui.data_br(t["vencimento"]))
            col[7].write("Vencido" if t["vencido"] else ROTULO_STATUS[t["status"]])
            col[8].button("Abrir", key=f"abrir_titulo_{t['id']}", on_click=_abrir_titulo, args=(t["id"],), help="Ver a trilha e dar baixa")
    if len(titulos) > exibidos:
        st.button(f"Mostrar mais ({len(titulos) - exibidos} restantes)", key="titulos_mais", on_click=_mostrar_mais, args=(exibidos,))


# ---- fluxo realizado

def secao_fluxo(ator) -> None:
    hoje = relogio.hoje()
    periodo = st.date_input(
        "Período (data da baixa)", value=(hoje - timedelta(days=29), hoje), format="DD/MM/YYYY", key="fluxo_periodo",
    )
    if len(periodo) != 2:
        st.info("Escolha a data inicial e a final.")
        return
    try:
        fluxo = svc.fluxo_realizado(ator.id, *periodo)
    except RegraDeNegocio as erro:
        st.error(str(erro))
        return
    col_e, col_s, col_saldo = st.columns(3)
    col_e.metric("Entradas", ui.brl(fluxo["entradas"]))
    col_s.metric("Saídas", ui.brl(fluxo["saidas"]))
    col_saldo.metric("Saldo do período", ui.brl(fluxo["saldo"]))
    st.caption(
        "Conta pela data da baixa, não pelo vencimento. Cartão pendente e contas em aberto ainda não entram. "
        "Fundo inicial, suprimento e sangria da gaveta ficam fora (aba Gaveta)."
    )
    if not fluxo["linhas"]:
        st.info("Nenhuma baixa no período.")
        return

    st.markdown("**Por dia**")
    st.dataframe(
        pd.DataFrame({
            "Dia": [ui.data_br(d["dia"]) for d in fluxo["por_dia"]],
            "Entradas": [ui.brl(d["entradas"]) for d in fluxo["por_dia"]],
            "Saídas": [ui.brl(d["saidas"]) for d in fluxo["por_dia"]],
            "Saldo": [ui.brl(d["saldo"]) for d in fluxo["por_dia"]],
        }),
        hide_index=True,
        width="stretch",
    )
    st.markdown("**Eventos e origem**")
    st.dataframe(
        pd.DataFrame({
            "Quando": [ui.data_hora_br(l["ocorrido_em"]) for l in fluxo["linhas"]],
            "Evento": [ROTULO_EVENTO[l["evento"]] for l in fluxo["linhas"]],
            "Descrição": [l["descricao"] for l in fluxo["linhas"]],
            "Categoria": [l["categoria_nome"] for l in fluxo["linhas"]],
            "Parceiro": [l["parceiro_nome"] or "" for l in fluxo["linhas"]],
            "Origem": [
                f"Compra #{l['compra_id']}" if l["compra_id"] else f"Venda #{l['venda_id']}" if l["venda_id"] else "Avulso"
                for l in fluxo["linhas"]
            ],
            "Título": [f"#{l['titulo_id']}" for l in fluxo["linhas"]],
            "Valor": [ui.brl(l["valor_assinado"]) for l in fluxo["linhas"]],
        }),
        hide_index=True,
        width="stretch",
    )


# ---- lançamento avulso

def secao_avulso(ator) -> None:
    st.caption("Despesa ou receita que não vem de compra nem de venda (aluguel, energia, outras receitas).")
    tipo = st.radio("Tipo", list(ROTULO_TIPO), format_func=lambda t: "Despesa (a pagar)" if t == "pagar" else "Receita (a receber)", horizontal=True, key="av_tipo")
    categorias = [c for c in svc.listar_categorias(ator.id, tipo) if c["nome"] not in (svc.CATEGORIA_COMPRA, svc.CATEGORIA_VENDA)]
    if tipo == "pagar":
        parceiros = {f["id"]: f["nome"] for f in svc_parceiros.listar(ator.id, "fornecedor", "", incluir_inativos=False)}
        rotulo_parceiro = "Fornecedor (opcional)"
    else:
        parceiros = {c["id"]: c["nome"] for c in svc_parceiros.listar(ator.id, "cliente", "", incluir_inativos=False)}
        rotulo_parceiro = "Cliente (opcional)"
    if not categorias:
        st.warning("Crie uma categoria deste tipo na aba Categorias.")
        return
    with st.form(f"avulso_{tipo}", clear_on_submit=True):
        col_cat, col_parceiro = st.columns(2)
        categoria_id = col_cat.selectbox("Categoria", [c["id"] for c in categorias], format_func={c["id"]: c["nome"] for c in categorias}.get)
        parceiro_id = col_parceiro.selectbox(rotulo_parceiro, [None, *parceiros], format_func=lambda i: "—" if i is None else parceiros[i])
        descricao = st.text_input("Descrição")
        col_valor, col_venc = st.columns(2)
        valor = col_valor.number_input("Valor (R$)", min_value=0.0, step=0.01, format="%.2f")
        vencimento = col_venc.date_input("Vencimento", value=relogio.hoje(), format="DD/MM/YYYY")
        liquidado = st.checkbox("Já foi pago/recebido hoje" if tipo == "pagar" else "Já foi recebido hoje")
        if st.form_submit_button("Lançar", type="primary"):
            ui.executar(
                svc.lancar_avulso, ator.id, tipo, categoria_id, descricao, f"{valor:.2f}", vencimento,
                parceiro_id if tipo == "pagar" else None, parceiro_id if tipo == "receber" else None, liquidado,
                sucesso="Lançamento registrado.",
            )


# ---- categorias

def secao_categorias(ator) -> None:
    with st.form("nova_categoria", clear_on_submit=True):
        col_nome, col_tipo = st.columns(2)
        nome = col_nome.text_input("Nome da categoria")
        tipo = col_tipo.selectbox("Tipo", list(ROTULO_TIPO), format_func=lambda t: "Despesa (a pagar)" if t == "pagar" else "Receita (a receber)")
        if st.form_submit_button("Criar categoria"):
            ui.executar(svc.criar_categoria, ator.id, nome, tipo, sucesso="Categoria criada.")

    categorias = svc.listar_categorias(ator.id, incluir_inativas=True)
    st.dataframe(
        pd.DataFrame({
            "Nome": [c["nome"] for c in categorias],
            "Tipo": [ROTULO_TIPO[c["tipo"]] for c in categorias],
            "Situação": ["Ativa" if c["ativo"] else "Inativa" for c in categorias],
        }),
        hide_index=True,
        width="stretch",
    )
    por_id = {c["id"]: c for c in categorias}
    escolhida = st.selectbox("Ativar ou inativar", list(por_id), format_func=lambda i: f"{por_id[i]['nome']} ({'ativa' if por_id[i]['ativo'] else 'inativa'})", key="cat_escolhida")
    destino = not por_id[escolhida]["ativo"]
    if st.button("Ativar" if destino else "Inativar", key="cat_alternar"):
        ui.executar(svc.definir_categoria_ativa, ator.id, escolhida, destino, sucesso="Categoria atualizada.")


# ---- gaveta (separada do fluxo)

def secao_gaveta(ator) -> None:
    st.caption(
        "Conferência do dinheiro físico, separada do fluxo financeiro: fundo inicial, suprimento e sangria "
        "movem a gaveta, mas não são receita nem despesa."
    )
    sessoes = svc_caixa.listar_sessoes(ator.id, 30)
    if not sessoes:
        st.info("Nenhuma sessão de caixa registrada.")
        return
    st.dataframe(
        pd.DataFrame({
            "Abertura": [ui.data_hora_br(s["aberta_em"]) for s in sessoes],
            "Situação": ["Aberta" if s["status"] == "aberta" else "Fechada" for s in sessoes],
            "Fundo inicial": [ui.brl(s["fundo_inicial"]) for s in sessoes],
            "Esperado": [ui.brl(s["esperado_atual"]) for s in sessoes],
            "Contado": [ui.brl(s["valor_contado"]) if s["valor_contado"] is not None else "" for s in sessoes],
            "Diferença": [ui.brl(s["diferenca"]) if s["diferenca"] is not None else "" for s in sessoes],
            "Aberta por": [s["aberta_por_nome"] for s in sessoes],
        }),
        hide_index=True,
        width="stretch",
    )


# ---- página

ator = auth.exigir_acesso(Funcao.FINANCEIRO)
st.title("Financeiro")
ui.mostrar_aviso()
secao = st.radio("Seção", SECOES, horizontal=True, label_visibility="collapsed", key="fin_secao")
try:
    {
        "Painel": secao_painel,
        "Pendências e baixa": secao_pendencias,
        "Fluxo realizado": secao_fluxo,
        "Lançamento avulso": secao_avulso,
        "Categorias": secao_categorias,
        "Gaveta": secao_gaveta,
    }[secao](ator)
except AcessoNegado as erro:
    st.error(str(erro))
