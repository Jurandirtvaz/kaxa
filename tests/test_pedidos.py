from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest

from kaxa import relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import caixa, categorias, estoque, parceiros, produtos
from kaxa.services import compras as svc_compras
from kaxa.services import pedidos as svc
from kaxa.services import usuarios as svc_usuarios
from kaxa.services import vendas

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def agua(atores):
    """Água a R$ 8,00 com 10 unidades em estoque."""
    chefe, _ = atores
    cat = categorias.criar(chefe.id, "Bebidas")
    produto = produtos.criar(chefe.id, cat["id"], "7891000100103", "Agua 500 ml", "8.00", 5, "4.00")
    fornecedor = parceiros.criar(chefe.id, "fornecedor", "Distribuidora X")
    compra = svc_compras.criar(chefe.id, fornecedor["id"], relogio.hoje() + timedelta(days=1), None, [(produto["id"], 10, "5.00")])
    svc_compras.receber(chefe.id, compra["id"])
    return produto


@pytest.fixture
def sessao(atores, agua):
    return caixa.abrir(atores[1].id, "40")


def contagem(banco, tabela, onde="true"):
    with banco() as conn:
        return conn.execute(f"SELECT count(*) AS n FROM {tabela} WHERE {onde}").fetchone()["n"]


def saldo(chefe, produto):
    return next(s["quantidade"] for s in estoque.saldos(chefe.id) if s["id"] == produto["id"])


def converter(op, pedido, sessao, meio="dinheiro", recebido="20", chave=None):
    return svc.converter(op.id, pedido["id"], sessao["id"], meio, chave or vendas.nova_chave(), recebido if meio == "dinheiro" else None)


def test_pedido_aberto_nao_mexe_em_estoque_caixa_nem_financeiro(atores, agua, sessao, banco):
    chefe, op = atores
    antes = {t: contagem(banco, t) for t in ("estoque_movimento", "caixa_movimento", "titulo", "venda")}
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)])
    orcamento = svc.criar(op.id, "orcamento", [(agua["id"], 3)])
    assert {t: contagem(banco, t) for t in antes} == antes
    assert saldo(chefe, agua) == 10 and caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("40.00")
    assert pedido["tipo"] == "pedido" and orcamento["tipo"] == "orcamento" and pedido["status"] == "aberto"
    detalhe = svc.obter(op.id, pedido["id"])
    assert detalhe["total"] == Decimal("16.00") and detalhe["itens"][0]["preco_unitario"] == Decimal("8.00")


def test_converter_usa_a_finalizacao_do_pdv_e_guarda_o_vinculo(atores, agua, sessao):
    chefe, op = atores
    cliente = parceiros.criar(chefe.id, "cliente", "Maria")
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)], cliente["id"], "Retira à tarde")
    venda = converter(op, pedido, sessao)
    assert venda["pedido_id"] == pedido["id"] and venda["cliente_id"] == cliente["id"]
    assert venda["total"] == Decimal("16.00") and venda["pagamento"]["troco"] == Decimal("4.00")
    assert venda["titulo"]["status"] == "liquidado"
    assert saldo(chefe, agua) == 8 and caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("56.00")
    convertido = svc.obter(op.id, pedido["id"])
    assert convertido["status"] == "convertido" and convertido["venda_id"] == venda["id"]


def test_converte_uma_unica_vez(atores, agua, sessao, banco):
    chefe, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)])
    converter(op, pedido, sessao)
    with pytest.raises(RegraDeNegocio, match="convertido"):
        converter(op, pedido, sessao)  # outra chave: é outra tentativa, não um reenvio
    assert contagem(banco, "venda") == 1 and saldo(chefe, agua) == 8


def test_reenviar_a_mesma_conversao_devolve_a_mesma_venda(atores, agua, sessao, banco):
    _, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)])
    chave = vendas.nova_chave()
    primeira = converter(op, pedido, sessao, chave=chave)
    segunda = converter(op, pedido, sessao, chave=chave)
    assert segunda["id"] == primeira["id"] and segunda["repetida"] is True and contagem(banco, "venda") == 1


def test_conversoes_simultaneas_geram_uma_venda_so(atores, agua, sessao, banco):
    chefe, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)])

    def tentar(_):
        try:
            converter(op, pedido, sessao)
            return "ok"
        except RegraDeNegocio:
            return "recusada"

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(tentar, range(4)))
    assert resultados.count("ok") == 1 and contagem(banco, "venda") == 1 and saldo(chefe, agua) == 8


def test_conversao_revalida_o_estoque_e_o_pedido_continua_aberto(atores, agua, sessao, banco):
    chefe, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 9)])
    estoque.contar(chefe.id, "Perda", {agua["id"]: 3})
    with pytest.raises(RegraDeNegocio, match="Estoque insuficiente"):
        converter(op, pedido, sessao, recebido="100")
    assert svc.obter(op.id, pedido["id"])["status"] == "aberto"
    assert contagem(banco, "venda") == 0 and caixa.resumo(op.id, sessao["id"])["esperado"] == Decimal("40.00")
    estoque.contar(chefe.id, "Reposição", {agua["id"]: 10})
    assert converter(op, pedido, sessao, recebido="100")["status"] == "concluida"


def test_o_preco_cotado_vale_na_conversao(atores, agua, sessao):
    chefe, op = atores
    pedido = svc.criar(op.id, "orcamento", [(agua["id"], 1)])
    produtos.atualizar(chefe.id, agua["id"], agua["categoria_id"], agua["codigo_barras"], agua["nome"], "9.50", 5, "4.00")
    venda = converter(op, pedido, sessao, recebido="10")
    assert venda["total"] == Decimal("8.00") and venda["itens"][0]["preco_unitario"] == Decimal("8.00")


def test_cancelar_so_pedido_aberto_e_cancelado_nao_converte(atores, agua, sessao, banco):
    _, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)])
    assert svc.cancelar(op.id, pedido["id"])["status"] == "cancelado"
    with pytest.raises(RegraDeNegocio, match="cancelado"):
        svc.cancelar(op.id, pedido["id"])
    with pytest.raises(RegraDeNegocio, match="cancelado"):
        converter(op, pedido, sessao)
    assert contagem(banco, "venda") == 0


def test_convertido_nao_cancela(atores, agua, sessao):
    _, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 2)])
    converter(op, pedido, sessao)
    with pytest.raises(RegraDeNegocio, match="convertido"):
        svc.cancelar(op.id, pedido["id"])


@pytest.mark.parametrize("tipo, itens, mensagem", [
    ("outro", [(1, 1)], "orçamento ou pedido"),
    ("pedido", [], "ao menos um item"),
    ("pedido", None, "ao menos um item"),
    ("pedido", [(1, 0)], "maior que zero"),
    ("pedido", [(999999, 1)], "Produto não encontrado"),
    ("pedido", [1], "inválida"),
])
def test_criacao_invalida_nao_grava_nada(atores, agua, banco, tipo, itens, mensagem):
    _, op = atores
    with pytest.raises(RegraDeNegocio, match=mensagem):
        svc.criar(op.id, tipo, itens)
    assert contagem(banco, "pedido") == 0 and contagem(banco, "pedido_item") == 0


def test_cliente_inativo_ou_produto_inativo_nao_entra(atores, agua, banco):
    chefe, op = atores
    cliente = parceiros.criar(chefe.id, "cliente", "Maria")
    parceiros.definir_ativo(chefe.id, "cliente", cliente["id"], False)
    with pytest.raises(RegraDeNegocio, match="Cliente"):
        svc.criar(op.id, "pedido", [(agua["id"], 1)], cliente["id"])
    produtos.definir_ativo(chefe.id, agua["id"], False)
    with pytest.raises(RegraDeNegocio, match="inativo"):
        svc.criar(op.id, "pedido", [(agua["id"], 1)])
    assert contagem(banco, "pedido") == 0


def test_listar_filtra_por_situacao_e_tipo(atores, agua, sessao):
    _, op = atores
    a = svc.criar(op.id, "pedido", [(agua["id"], 1)])
    b = svc.criar(op.id, "orcamento", [(agua["id"], 1)])
    svc.cancelar(op.id, b["id"])
    assert [p["id"] for p in svc.listar(op.id)] == [b["id"], a["id"]]
    assert [p["id"] for p in svc.listar(op.id, status="aberto")] == [a["id"]]
    assert [p["id"] for p in svc.listar(op.id, tipo="orcamento")] == [b["id"]]
    with pytest.raises(RegraDeNegocio):
        svc.listar(op.id, status="x")


def test_exige_login_ativo(atores, agua, sessao):
    with pytest.raises(AcessoNegado):
        svc.criar(None, "pedido", [(agua["id"], 1)])


def test_banco_barra_mudar_itens_e_excluir_pedido_nao_aberto(atores, agua, sessao, banco):
    _, op = atores
    pedido = svc.criar(op.id, "pedido", [(agua["id"], 1)])
    converter(op, pedido, sessao, recebido="8")
    for sql in (
        "DELETE FROM pedido WHERE id = %s",
        "UPDATE pedido_item SET quantidade = 5 WHERE pedido_id = %s",
        "DELETE FROM pedido_item WHERE pedido_id = %s",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            with banco() as conn:
                conn.execute(sql, (pedido["id"],))
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            conn.execute("INSERT INTO pedido_item (pedido_id, produto_id, quantidade, preco_unitario) VALUES (%s, %s, 1, 8)", (pedido["id"], agua["id"] + 1))


def test_operador_nao_enxerga_nem_mexe_em_documento_de_outra_pessoa(atores, agua, sessao, banco):
    chefe, op = atores
    do_gestor = svc.criar(chefe.id, "pedido", [(agua["id"], 2)])
    meu = svc.criar(op.id, "orcamento", [(agua["id"], 1)])
    assert [d["id"] for d in svc.listar(op.id)] == [meu["id"]]
    assert sorted(d["id"] for d in svc.listar(chefe.id)) == sorted([do_gestor["id"], meu["id"]])
    antes = {t: contagem(banco, t) for t in ("estoque_movimento", "caixa_movimento", "titulo", "venda")}
    for acao in (
        lambda: svc.obter(op.id, do_gestor["id"]),
        lambda: svc.cancelar(op.id, do_gestor["id"]),
        lambda: converter(op, do_gestor, sessao),
    ):
        with pytest.raises(RegraDeNegocio, match="não encontrado"):
            acao()
    assert {t: contagem(banco, t) for t in antes} == antes
    assert svc.obter(chefe.id, do_gestor["id"])["status"] == "aberto"
    # o gestor enxerga e converte o documento do operador
    assert svc.obter(chefe.id, meu["id"])["criado_por"] == op.id
    assert converter(chefe, meu, sessao)["pedido_id"] == meu["id"]
