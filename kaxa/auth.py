"""Identidade (login Google) e autorização das páginas.

`identidade()` diz quem é a pessoa. `usuario_atual()` e `exigir_acesso()` consultam
o cadastro no banco a cada execução: perfil e status nunca ficam em cache na sessão,
então desativar um usuário vale já na próxima ação dele.
"""
from dataclasses import dataclass

import streamlit as st

from kaxa import permissoes
from kaxa.permissoes import Funcao
from kaxa.services import usuarios as svc_usuarios
from kaxa.services.usuarios import Usuario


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


def _gestores_iniciais() -> list[str]:
    try:
        return list(st.secrets["app"]["gestores_iniciais"])
    except (KeyError, FileNotFoundError):
        return []


def usuario_atual() -> Usuario | None:
    """Usuário cadastrado da sessão (qualquer status), ou None para visitante.

    Cria o cadastro no primeiro login. Lança AcessoNegado se o e-mail pertence a outra conta Google.
    """
    ident = identidade()
    if ident is None:
        return None
    return svc_usuarios.resolver_acesso(ident.sub, ident.email, ident.nome, _gestores_iniciais())


def exigir_acesso(funcao: Funcao) -> Usuario:
    """Guard de página: exige login, cadastro ativo e perfil com a função. Senão mostra o motivo e para."""
    from kaxa import ui  # import tardio: ui depende de auth
    from kaxa.erros import AcessoNegado

    ident = exigir_login()
    try:
        usuario = usuario_atual()
    except AcessoNegado as erro:
        ui.mostrar_acesso_negado(ident, str(erro))
        st.stop()
    if not usuario.ativo:
        ui.mostrar_acesso_negado(ident, ui.motivo_status(usuario.status))
        st.stop()
    if not permissoes.perfil_pode(usuario.perfil, funcao):
        ui.mostrar_acesso_negado(ident, "Seu perfil não tem permissão para esta página.", com_titulo=False)
        st.stop()
    return usuario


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
