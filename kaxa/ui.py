"""Componentes de interface compartilhados entre páginas."""
import streamlit as st

from kaxa import auth


def mostrar_entrada(conta_invalida: bool = False) -> None:
    from kaxa import tema

    with st.container(key="hero"):
        st.image(tema.LOGO, width=300)
        st.html('<p class="kx-lema">O caixa da sua loja, <b>sem complicação</b>.</p>')
        if conta_invalida:
            st.error(
                "Esta conta Google não pôde ser identificada (e-mail ausente ou não verificado). "
                "Saia e entre com outra conta."
            )
            st.button("Sair", on_click=auth.sair)
            return

        st.button("Entrar com Google", type="primary", on_click=auth.entrar)
        st.caption("Cancelou ou o login falhou? Clique em **Entrar com Google** para tentar de novo.")


def motivo_status(status: str) -> str:
    if status == "pendente":
        return "Seu cadastro aguarda aprovação de um gestor."
    if status == "inativo":
        return "Seu acesso foi desativado. Procure um gestor."
    return "Seu acesso não está ativo."


def mostrar_acesso_negado(ident, motivo: str, com_titulo: bool = True) -> None:
    if com_titulo:
        st.title("Acesso negado")
    st.error(motivo)
    st.caption(f"Conta: {ident.email}")
    st.button("Sair", on_click=auth.sair, key="sair_negado")


def executar(acao, *args, sucesso: str) -> None:
    """Roda uma ação de serviço. Erro de regra aparece na tela; sucesso recarrega a página com aviso."""
    from kaxa.erros import AcessoNegado, RegraDeNegocio

    try:
        acao(*args)
    except (RegraDeNegocio, AcessoNegado) as erro:
        st.error(str(erro))
        return
    st.session_state["_aviso"] = sucesso
    st.rerun()


def mostrar_aviso() -> None:
    aviso = st.session_state.pop("_aviso", None)
    if aviso:
        st.success(aviso)


def brl(valor) -> str:
    """12345.5 -> 'R$ 12.345,50'."""
    texto = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def data_br(valor) -> str:
    return valor.strftime("%d/%m/%Y") if valor else ""


def data_hora_br(valor) -> str:
    """Momento (com fuso) no horário da loja: '20/11/2026 18:30'."""
    from kaxa import relogio

    return valor.astimezone(relogio.FUSO).strftime("%d/%m/%Y %H:%M") if valor else ""
