"""Orçamento e pedido do balcão: documentos comerciais que NÃO mexem em estoque, caixa nem financeiro.

O operador só enxerga e só mexe nos documentos que ele mesmo criou; o gestor, em todos.

Um documento aberto pode ser cancelado ou convertido uma única vez em venda. A conversão usa a mesma
finalização do PDV (`vendas.finalizar_na_transacao`): revalida o saldo, grava todos os efeitos da venda
e guarda o vínculo com a origem. Os preços ficam congelados como cotados no documento.
"""
from kaxa import db, permissoes, relogio, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import parceiros as repo_parceiros
from kaxa.repositories import pedidos as repo
from kaxa.repositories import produtos as repo_produtos
from kaxa.services import vendas

TIPOS = ("orcamento", "pedido")
ROTULO_TIPO = {"orcamento": "Orçamento", "pedido": "Pedido"}
STATUS = ("aberto", "convertido", "cancelado")


def _ve_todos(usuario: dict) -> bool:
    return permissoes.perfil_pode(usuario["perfil"], Funcao.HISTORICO_VENDAS)


def _do_ator(usuario: dict, pedido: dict | None) -> dict:
    """Documento de outra pessoa some para o operador: responde como se não existisse."""
    if pedido is None or (pedido["criado_por"] != usuario["id"] and not _ve_todos(usuario)):
        raise RegraDeNegocio("Pedido não encontrado.")
    return pedido


def _aberto(conn, usuario: dict, pedido_id: int) -> dict:
    pedido = _do_ator(usuario, repo.travar(conn, pedido_id))
    if pedido["status"] != "aberto":
        raise RegraDeNegocio(f"O documento está {pedido['status']} e não pode mais ser alterado.")
    return pedido


def criar(ator_id: int, tipo: str, itens, cliente_id: int | None = None, observacao=None) -> dict:
    """Abre o orçamento ou pedido com `itens` [(produto_id, quantidade)]. O preço cotado é o do cadastro
    agora. Tudo ou nada: um item inválido desfaz o documento inteiro."""
    if tipo not in TIPOS:
        raise RegraDeNegocio("Escolha orçamento ou pedido.")
    observacao = validacao.texto_opcional(observacao, "a observação", 300)
    juntos: dict[int, int] = {}
    for item in itens or ():
        try:
            produto_id, quantidade = item
        except (TypeError, ValueError):
            raise RegraDeNegocio("Lista de itens inválida.") from None
        if isinstance(produto_id, bool) or not isinstance(produto_id, int):
            raise RegraDeNegocio("Lista de itens inválida.")
        juntos[produto_id] = juntos.get(produto_id, 0) + validacao.inteiro_positivo(quantidade, "a quantidade")
    if not juntos:
        raise RegraDeNegocio("Adicione ao menos um item.")
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.VENDA)
        if cliente_id is not None:
            cliente = repo_parceiros.por_id(conn, "cliente", cliente_id)
            if cliente is None or not cliente["ativo"]:
                raise RegraDeNegocio("Cliente não encontrado ou inativo.")
        em = relogio.agora()
        pedido = repo.criar(conn, tipo, cliente_id, observacao, ator_id, em)
        for produto_id in sorted(juntos):
            produto = repo_produtos.por_id(conn, produto_id)
            if produto is None:
                raise RegraDeNegocio("Produto não encontrado.")
            if not produto["ativo"]:
                raise RegraDeNegocio(f"O produto {produto['nome']} está inativo.")
            repo.inserir_item(conn, pedido["id"], produto_id, juntos[produto_id], produto["preco_venda"])
        return pedido


def cancelar(ator_id: int, pedido_id: int) -> dict:
    """Cancela o documento aberto. Não há efeito a desfazer: ele nunca mexeu em estoque nem financeiro."""
    with db.transacao() as conn:
        usuario = permissoes.exigir(conn, ator_id, Funcao.VENDA)
        _aberto(conn, usuario, pedido_id)
        return repo.marcar_cancelado(conn, pedido_id, relogio.agora())


def converter(
    ator_id: int, pedido_id: int, sessao_id: int, meio: str, chave, valor_recebido=None, referencia=None,
) -> dict:
    """Converte o documento aberto em venda, uma única vez, pela finalização do PDV. Devolve a venda."""
    with db.transacao() as conn:
        usuario = permissoes.exigir(conn, ator_id, Funcao.VENDA)
        _do_ator(usuario, repo.travar(conn, pedido_id))
        return vendas.finalizar_na_transacao(
            conn, ator_id, sessao_id, None, meio, chave, valor_recebido, referencia, pedido_id=pedido_id,
        )


def obter(ator_id: int, pedido_id: int) -> dict:
    with db.transacao() as conn:
        usuario = permissoes.exigir(conn, ator_id, Funcao.VENDA)
        pedido = _do_ator(usuario, repo.com_cliente(conn, pedido_id))
        pedido["itens"] = repo.itens(conn, pedido_id)
        return pedido


def listar(ator_id: int, status: str | None = None, tipo: str | None = None, limite: int = 200) -> list[dict]:
    if status is not None and status not in STATUS:
        raise RegraDeNegocio("Situação inválida.")
    if tipo is not None and tipo not in TIPOS:
        raise RegraDeNegocio("Tipo inválido.")
    with db.transacao() as conn:
        usuario = permissoes.exigir(conn, ator_id, Funcao.VENDA)
        return repo.listar(conn, status, tipo, limite, None if _ve_todos(usuario) else usuario["id"])
