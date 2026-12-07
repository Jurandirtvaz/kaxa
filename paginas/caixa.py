"""Caixa (gestor e operador): abrir com fundo inicial, suprimento, sangria, conferência do esperado e fechamento."""
import pandas as pd
import streamlit as st

from kaxa import auth, ui
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.services import caixa as svc
from kaxa.services import vendas as svc_vendas

ROTULO_STATUS = {"aberta": "Aberta", "fechada": "Fechada"}


def _movimentos(movimentos: list[dict]) -> None:
    st.markdown("**Movimentos da gaveta**")
    st.dataframe(
        pd.DataFrame({
            "Hora": [ui.data_hora_br(m["criado_em"]) for m in movimentos],
            "Tipo": [svc.ROTULO_TIPO[m["tipo"]] for m in movimentos],
            "Valor": [ui.brl(m["valor"]) for m in movimentos],
            "Motivo": [m["motivo"] or "" for m in movimentos],
            "Responsável": [m["responsavel"] for m in movimentos],
        }),
        hide_index=True,
        width="stretch",
    )


def _vendas_por_meio(ator, sessao_id: int) -> None:
    por_meio = svc_vendas.resumo_por_meio(ator.id, sessao_id)
    if not por_meio:
        return
    st.markdown("**Vendas do turno por meio de pagamento**")
    st.dataframe(
        pd.DataFrame({
            "Meio": [svc_vendas.ROTULO_MEIO[r["meio"]] for r in por_meio],
            "Vendas": [r["vendas"] for r in por_meio],
            "Total": [ui.brl(r["total"]) for r in por_meio],
            "Na gaveta": ["Sim" if r["meio"] == "dinheiro" else "Não" for r in por_meio],
        }),
        hide_index=True,
        width="stretch",
    )


# ---- caixa fechado: abrir

def secao_abrir(ator) -> None:
    st.info("O caixa está fechado. Informe o dinheiro que está na gaveta para começar o turno.")
    with st.form("abrir_caixa"):
        fundo = st.number_input("Fundo inicial (R$)", min_value=0.0, step=0.01, format="%.2f", value=0.0)
        if st.form_submit_button("Abrir caixa", type="primary"):
            ui.executar(svc.abrir, ator.id, f"{fundo:.2f}", sucesso="Caixa aberto.")


# ---- caixa aberto

def _movimento_manual(ator, sessao_id: int, titulo: str, chave: str, acao, sucesso: str) -> None:
    st.markdown(f"**{titulo}**")
    with st.form(chave, clear_on_submit=True):
        valor = st.number_input("Valor (R$)", min_value=0.0, step=0.01, format="%.2f", value=0.0, key=f"{chave}_valor")
        motivo = st.text_input("Motivo (obrigatório)", key=f"{chave}_motivo")
        if st.form_submit_button(titulo):
            ui.executar(acao, ator.id, sessao_id, f"{valor:.2f}", motivo, sucesso=sucesso)


def _fechar(ator, sessao_id: int, contado) -> None:
    try:
        fechada = svc.fechar(ator.id, sessao_id, f"{contado:.2f}")
    except (RegraDeNegocio, AcessoNegado) as erro:
        st.error(str(erro))
        return
    diferenca = fechada["diferenca"]
    situacao = "sem diferença" if diferenca == 0 else ("sobra de " if diferenca > 0 else "falta de ") + ui.brl(abs(diferenca))
    st.session_state["_aviso"] = (
        f"Caixa fechado. Esperado {ui.brl(fechada['valor_esperado'])}, contado {ui.brl(fechada['valor_contado'])}: {situacao}."
    )
    st.rerun()


def secao_aberta(ator, sessao: dict) -> None:
    resumo = svc.resumo(ator.id, sessao["id"])
    totais = resumo["totais"]
    st.success(f"Caixa aberto em {ui.data_hora_br(sessao['aberta_em'])} por {sessao['aberta_por_nome']}.")

    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("Fundo inicial", ui.brl(totais["fundo_inicial"]))
    col_b.metric("Suprimentos", ui.brl(totais["suprimento"]))
    col_c.metric("Sangrias", ui.brl(-totais["sangria"]))
    col_d.metric("Esperado na gaveta", ui.brl(resumo["esperado"]))
    if totais["venda_dinheiro"] or totais["devolucao_dinheiro"]:
        st.caption(
            f"Vendas em dinheiro: {ui.brl(totais['venda_dinheiro'])} · "
            f"Devoluções em dinheiro: {ui.brl(-totais['devolucao_dinheiro'])}"
        )
    st.caption("Esperado = fundo inicial + vendas em dinheiro + suprimentos − sangrias − devoluções em dinheiro. Pix e cartão não passam pela gaveta.")

    col_sup, col_san = st.columns(2)
    with col_sup:
        _movimento_manual(ator, sessao["id"], "Suprimento", "suprimento", svc.suprimento, "Suprimento registrado.")
    with col_san:
        _movimento_manual(ator, sessao["id"], "Sangria", "sangria", svc.sangria, "Sangria registrada.")

    _vendas_por_meio(ator, sessao["id"])
    _movimentos(resumo["movimentos"])

    st.divider()
    st.markdown("**Fechar o caixa**")
    st.caption("Conte o dinheiro da gaveta e informe o valor. A diferença (contado − esperado) fica registrada. Depois de fechar não há como reabrir.")
    contado = st.number_input("Valor contado (R$)", min_value=0.0, step=0.01, format="%.2f", value=None, key="contado")
    if contado is not None:
        diferenca = round(contado - float(resumo["esperado"]), 2)
        if diferenca == 0:
            st.caption("Sem diferença: o valor contado confere com o esperado.")
        else:
            st.warning(f"Diferença prevista: {ui.brl(diferenca)} ({'sobra' if diferenca > 0 else 'falta'}).")
    confirmar = st.checkbox("Confirmo a contagem e quero fechar o caixa", key="confirma_fechar")
    if st.button("Fechar caixa", type="primary", disabled=contado is None or not confirmar, key="fechar"):
        _fechar(ator, sessao["id"], contado)


# ---- histórico

def secao_historico(ator) -> None:
    sessoes = svc.listar_sessoes(ator.id)
    st.subheader("Turnos anteriores")
    if not sessoes:
        st.info("Nenhum turno registrado ainda.")
        return
    st.dataframe(
        pd.DataFrame({
            "Turno": [f"#{s['id']}" for s in sessoes],
            "Situação": [ROTULO_STATUS[s["status"]] for s in sessoes],
            "Aberto em": [ui.data_hora_br(s["aberta_em"]) for s in sessoes],
            "Aberto por": [s["aberta_por_nome"] for s in sessoes],
            "Fundo": [ui.brl(s["fundo_inicial"]) for s in sessoes],
            "Fechado em": [ui.data_hora_br(s["fechada_em"]) for s in sessoes],
            "Fechado por": [s["fechada_por_nome"] or "" for s in sessoes],
            "Esperado": [ui.brl(s["valor_esperado"]) if s["status"] == "fechada" else "" for s in sessoes],
            "Contado": [ui.brl(s["valor_contado"]) if s["status"] == "fechada" else "" for s in sessoes],
            "Diferença": [ui.brl(s["diferenca"]) if s["status"] == "fechada" else "" for s in sessoes],
        }),
        hide_index=True,
        width="stretch",
    )


# ---- página

ator = auth.exigir_acesso(Funcao.CAIXA)
st.title("Caixa")
ui.mostrar_aviso()

sessao = svc.sessao_atual(ator.id)
if sessao is None:
    secao_abrir(ator)
else:
    secao_aberta(ator, sessao)
secao_historico(ator)
