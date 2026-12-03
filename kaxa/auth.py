"""Identidade e sessão via login Google (OIDC do Streamlit).

Esta etapa cobre só identidade: quem é a pessoa. Autorização por perfil
(gestor/operador) entra na etapa 04, sobre `identidade()`.
"""
from dataclasses import dataclass

import streamlit as st


@dataclass(frozen=True)
class Identidade:
    sub: str      # identificador estável do Google; base da identidade
    email: str
    nome: str
    foto: str | None


def esta_logado() -> bool:
    return bool(st.user.get("is_logged_in", False))


def identidade() -> Identidade | None:
    """Identidade da sessão atual, ou None para visitante.

    Conta sem `sub` ou com e-mail não verificado é tratada como visitante,
    pois a etapa 04 vincula acesso por e-mail e `sub`.
    """
    if not esta_logado():
        return None
    sub = st.user.get("sub")
    email = st.user.get("email")
    if not sub or not email or st.user.get("email_verified") is False:
        return None
    return Identidade(
        sub=str(sub),
        email=str(email).lower(),
        nome=str(st.user.get("name") or email),
        foto=st.user.get("picture"),
    )


def exigir_login() -> Identidade:
    """Guard para toda página interna: visitante vê a entrada e a página para."""
    ident = identidade()
    if ident is None:
        from kaxa import ui  # import tardio: ui depende de auth
        ui.mostrar_entrada(conta_invalida=esta_logado())
        st.stop()
    return ident


def entrar() -> None:
    st.login()  # provedor único: lê a seção [auth] plana do secrets.toml


def sair() -> None:
    st.logout()
