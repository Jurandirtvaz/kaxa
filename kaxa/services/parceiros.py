"""Cadastro de fornecedores e clientes (mesma estrutura). Manutenção é do gestor;
o balcão só consulta clientes ativos."""
from kaxa import db, permissoes, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import parceiros as repo
from kaxa.services._erros_db import traduzir

FORNECEDOR = "fornecedor"
CLIENTE = "cliente"
_ROTULO = {FORNECEDOR: "fornecedor", CLIENTE: "cliente"}


def _tabela(tipo: str) -> str:
    if tipo not in repo.TABELAS:
        raise ValueError(f"Tipo inválido: {tipo}")
    return tipo


def _duplicado(tipo: str) -> dict[str, str]:
    return {f"{tipo}_documento_uk": f"Já existe {_ROTULO[tipo]} com este documento."}


def _vinculo(tipo: str) -> str:
    return f"O {_ROTULO[tipo]} tem histórico vinculado. Inative-o em vez de remover."


def _dados(nome, documento, telefone, email) -> dict:
    return {
        "nome": validacao.texto_obrigatorio(nome, "o nome", 120),
        "documento": validacao.documento(documento),
        "telefone": validacao.texto_opcional(telefone, "o telefone", 30),
        "email": validacao.email(email),
    }


def _existente(conn, tipo: str, parceiro_id: int) -> dict:
    parceiro = repo.por_id(conn, tipo, parceiro_id)
    if parceiro is None:
        raise RegraDeNegocio(f"{_ROTULO[tipo].capitalize()} não encontrado.")
    return parceiro


def listar(ator_id: int, tipo: str, busca: str = "", incluir_inativos: bool = True) -> list[dict]:
    tipo = _tabela(tipo)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        return repo.listar(conn, tipo, busca, incluir_inativos)


def criar(ator_id: int, tipo: str, nome, documento=None, telefone=None, email=None) -> dict:
    tipo = _tabela(tipo)
    dados = _dados(nome, documento, telefone, email)
    with db.transacao() as conn, traduzir(_duplicado(tipo)):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        return repo.criar(conn, tipo, dados)


def atualizar(ator_id: int, tipo: str, parceiro_id: int, nome, documento=None, telefone=None, email=None) -> dict:
    tipo = _tabela(tipo)
    dados = _dados(nome, documento, telefone, email)
    with db.transacao() as conn, traduzir(_duplicado(tipo)):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, tipo, parceiro_id)
        return repo.atualizar(conn, tipo, parceiro_id, dados)


def definir_ativo(ator_id: int, tipo: str, parceiro_id: int, ativo: bool) -> None:
    tipo = _tabela(tipo)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, tipo, parceiro_id)
        repo.definir_ativo(conn, tipo, parceiro_id, ativo)


def remover(ator_id: int, tipo: str, parceiro_id: int) -> None:
    """Remove só registro sem vínculo. Com compras ou vendas, o banco recusa e o caminho é inativar."""
    tipo = _tabela(tipo)
    with db.transacao() as conn, traduzir({}, _vinculo(tipo)):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, tipo, parceiro_id)
        repo.remover(conn, tipo, parceiro_id)


def buscar_clientes_para_venda(ator_id: int, busca: str, limite: int = 20) -> list[dict]:
    """Consulta do balcão (orçamento, pedido, venda): só clientes ativos; devolve id, nome e documento."""
    busca = (busca or "").strip()
    if not busca:
        return []
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CONSULTA_PDV)
        return repo.buscar_para_venda(conn, CLIENTE, busca, limite)
