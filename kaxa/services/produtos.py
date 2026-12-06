"""Cadastro de produtos (gestor) e consulta do balcão (gestor e operador).

O código não é informado: o banco o gera em sequência crescente e ele nunca muda."""
from decimal import Decimal

from kaxa import db, permissoes, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import categorias as repo_categorias
from kaxa.repositories import produtos as repo
from kaxa.services._erros_db import traduzir

_DUPLICADO = {
    "produto_codigo_barras_uk": "Já existe um produto com este código de barras.",
}
_VINCULO = "O produto tem histórico vinculado (estoque, compras ou vendas). Inative-o em vez de remover."


def _dados(categoria_id: int, codigo_barras, nome, preco_venda, estoque_minimo, custo) -> dict:
    return {
        "categoria_id": categoria_id,
        "codigo_barras": validacao.codigo_barras(codigo_barras),
        "nome": validacao.nome(nome, "o nome do produto", 120),
        "preco_venda": validacao.dinheiro(preco_venda, "o preço de venda"),
        "estoque_minimo": validacao.inteiro_nao_negativo(estoque_minimo, "o estoque mínimo"),
        "custo": validacao.custo(custo),
    }


def _categoria_ativa(conn, categoria_id: int) -> None:
    categoria = repo_categorias.por_id(conn, categoria_id)
    if categoria is None:
        raise RegraDeNegocio("Categoria não encontrada.")
    if not categoria["ativo"]:
        raise RegraDeNegocio("A categoria está inativa. Escolha outra ou reative-a.")


def _existente(conn, produto_id: int) -> dict:
    produto = repo.por_id(conn, produto_id)
    if produto is None:
        raise RegraDeNegocio("Produto não encontrado.")
    return produto


def listar(ator_id: int, busca: str = "", incluir_inativos: bool = True) -> list[dict]:
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        return repo.listar(conn, busca, incluir_inativos)


def proximo_codigo(ator_id: int) -> int:
    """Código previsto para o próximo cadastro, para a tela mostrar. O número definitivo vem do INSERT."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        return repo.proximo_codigo(conn)


def criar(ator_id: int, categoria_id: int, codigo_barras, nome, preco_venda: Decimal | str, estoque_minimo: int = 0, custo: Decimal | str | None = None) -> dict:
    """custo (preço de compra) é opcional e só aparece para o gestor."""
    dados = _dados(categoria_id, codigo_barras, nome, preco_venda, estoque_minimo, custo)
    with db.transacao() as conn, traduzir(_DUPLICADO):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _categoria_ativa(conn, categoria_id)
        return repo.criar(conn, dados)


def atualizar(ator_id: int, produto_id: int, categoria_id: int, codigo_barras, nome, preco_venda: Decimal | str, estoque_minimo: int = 0, custo: Decimal | str | None = None) -> dict:
    """O código não muda. Preço e custo novos valem daqui em diante; vendas e compras gravam o próprio valor histórico."""
    dados = _dados(categoria_id, codigo_barras, nome, preco_venda, estoque_minimo, custo)
    with db.transacao() as conn, traduzir(_DUPLICADO):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        atual = _existente(conn, produto_id)
        if categoria_id != atual["categoria_id"]:
            _categoria_ativa(conn, categoria_id)
        return repo.atualizar(conn, produto_id, dados)


def definir_ativo(ator_id: int, produto_id: int, ativo: bool) -> None:
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        produto = _existente(conn, produto_id)
        if ativo and not produto["ativo"]:
            _categoria_ativa(conn, produto["categoria_id"])
        repo.definir_ativo(conn, produto_id, ativo)


def remover(ator_id: int, produto_id: int) -> None:
    """Remove só produto sem vínculo. Com estoque, compra ou venda, o banco recusa e o caminho é inativar."""
    with db.transacao() as conn, traduzir({}, _VINCULO):
        permissoes.exigir(conn, ator_id, Funcao.CADASTROS)
        _existente(conn, produto_id)
        repo.remover(conn, produto_id)


def buscar_para_venda(ator_id: int, busca: str, limite: int = 20) -> list[dict]:
    """Consulta do PDV por nome, código ou barras. Só produtos ativos; devolve apenas
    id, codigo, codigo_barras, nome e preco_venda (sem estoque mínimo, categoria ou datas)."""
    busca = (busca or "").strip()
    if not busca:
        return []
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.CONSULTA_PDV)
        return repo.buscar_para_venda(conn, busca, limite)
