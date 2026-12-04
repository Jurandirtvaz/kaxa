"""Cadastro de categorias. Manutenção é do gestor."""
from kaxa import db, permissoes, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import categorias as repo
from kaxa.services._erros_db import traduzir

_DUPLICADA = {"categoria_nome_uk": "Já existe uma categoria com este nome."}
_VINCULO = "A categoria tem produtos vinculados. Inative-a em vez de remover."


def _existente(conn, categoria_id: int) -> dict:
    categoria = repo.por_id(conn, categoria_id)
    if categoria is None:
        raise RegraDeNegocio("Categoria não encontrada.")
    return categoria


def listar(ator_id: int, incluir_inativas: bool = True) -> list[dict]:
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        return repo.listar(conn, incluir_inativas)


def criar(ator_id: int, nome: str) -> dict:
    nome = validacao.texto_obrigatorio(nome, "o nome da categoria", 80)
    with db.transacao() as conn, traduzir(_DUPLICADA):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        return repo.criar(conn, nome)


def atualizar(ator_id: int, categoria_id: int, nome: str) -> dict:
    nome = validacao.texto_obrigatorio(nome, "o nome da categoria", 80)
    with db.transacao() as conn, traduzir(_DUPLICADA):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, categoria_id)
        return repo.atualizar(conn, categoria_id, nome)


def definir_ativo(ator_id: int, categoria_id: int, ativo: bool) -> None:
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, categoria_id)
        repo.definir_ativo(conn, categoria_id, ativo)


def remover(ator_id: int, categoria_id: int) -> None:
    """Remove só categoria sem vínculo. Com produtos (histórico), o banco recusa e o caminho é inativar."""
    with db.transacao() as conn, traduzir({}, _VINCULO):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, categoria_id)
        repo.remover(conn, categoria_id)
