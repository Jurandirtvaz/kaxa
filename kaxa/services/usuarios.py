"""Regras de usuários: resolução do acesso após o login e gestão pelo gestor."""
from dataclasses import dataclass

from kaxa import db, permissoes
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import usuarios as repo

PERFIS = ("gestor", "operador")


@dataclass(frozen=True)
class Usuario:
    id: int
    email: str
    nome: str
    perfil: str
    status: str

    @property
    def ativo(self) -> bool:
        return self.status == "ativo"


def _usuario(linha: dict) -> Usuario:
    return Usuario(linha["id"], linha["email"], linha["nome"], linha["perfil"], linha["status"])


def _normalizar_email(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise RegraDeNegocio("Informe um e-mail válido.")
    return email


# ---------------------------------------------------------------- após o login

def resolver_acesso(sub: str, email: str, nome: str, gestores_iniciais: list[str] | tuple[str, ...] = ()) -> Usuario:
    """Liga a identidade Google ao cadastro e devolve o usuário (de qualquer status).

    1. Já vinculado ao `sub`: devolve.
    2. E-mail pré-cadastrado sem `sub`: vincula.
    3. E-mail desconhecido: cria. Em `gestores_iniciais` nasce ativo/gestor; os demais, operador pendente.
    Conta cujo e-mail já está vinculado a outro `sub` é negada.
    """
    email = _normalizar_email(email)
    iniciais = {e.strip().lower() for e in gestores_iniciais}
    with db.transacao() as conn:
        linha = None
        for _ in range(2):  # a 2ª volta cobre corrida com outra sessão criando o mesmo e-mail
            linha = repo.por_sub(conn, sub)
            if linha is None:
                existente = repo.por_email(conn, email)
                if existente is not None:
                    if existente["google_sub"] not in (None, sub):
                        raise AcessoNegado("Este e-mail está vinculado a outra conta Google.")
                    linha = repo.vincular_sub(conn, existente["id"], sub)
                else:
                    inicial = email in iniciais
                    linha = repo.criar(
                        conn, email, nome or email,
                        "gestor" if inicial else "operador",
                        "ativo" if inicial else "pendente",
                        sub,
                    )
            if linha is not None:
                break
        if linha is None:
            raise AcessoNegado("Não foi possível vincular a conta. Tente novamente.")
        if linha["status"] == "ativo":
            repo.registrar_acesso(conn, linha["id"])
        return _usuario(linha)


# ---------------------------------------------------------------- gestão (gestor)

def listar(ator_id: int) -> list[dict]:
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.USUARIOS)
        return repo.listar(conn)


def pre_cadastrar(ator_id: int, email: str, nome: str, perfil: str) -> None:
    """Autoriza um e-mail antes do primeiro login; o `sub` é vinculado quando a pessoa entrar."""
    email = _normalizar_email(email)
    nome = (nome or "").strip()
    if not nome:
        raise RegraDeNegocio("Informe o nome.")
    if perfil not in PERFIS:
        raise RegraDeNegocio("Perfil inválido.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.USUARIOS)
        if repo.criar(conn, email, nome, perfil, "ativo") is None:
            raise RegraDeNegocio("Já existe usuário com este e-mail.")


def _alvo(conn, alvo_id: int) -> dict:
    alvo = repo.por_id(conn, alvo_id)
    if alvo is None:
        raise RegraDeNegocio("Usuário não encontrado.")
    return alvo


def _preservar_gestor_ativo(conn, alvo: dict) -> None:
    """Impede deixar o sistema sem nenhum gestor ativo."""
    if alvo["perfil"] == "gestor" and alvo["status"] == "ativo":
        restantes = [g for g in repo.travar_gestores_ativos(conn) if g["id"] != alvo["id"]]
        if not restantes:
            raise RegraDeNegocio("Deve restar ao menos um gestor ativo.")


def alterar_perfil(ator_id: int, alvo_id: int, perfil: str) -> None:
    if perfil not in PERFIS:
        raise RegraDeNegocio("Perfil inválido.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.USUARIOS)
        alvo = _alvo(conn, alvo_id)
        if alvo["perfil"] == perfil:
            return
        if perfil != "gestor":
            _preservar_gestor_ativo(conn, alvo)
        repo.atualizar_perfil(conn, alvo_id, perfil)


def definir_status(ator_id: int, alvo_id: int, status: str) -> None:
    """Ativa (pendente ou inativo → ativo) ou desativa (→ inativo)."""
    if status not in ("ativo", "inativo"):
        raise RegraDeNegocio("Status inválido.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.USUARIOS)
        alvo = _alvo(conn, alvo_id)
        if alvo["status"] == status:
            return
        if status == "inativo":
            _preservar_gestor_ativo(conn, alvo)
        repo.atualizar_status(conn, alvo_id, status)
