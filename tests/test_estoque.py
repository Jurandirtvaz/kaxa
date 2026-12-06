from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import psycopg
import pytest

from kaxa import db, relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import categorias, produtos
from kaxa.services import estoque as svc
from kaxa.services import usuarios as svc_usuarios

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def agua(atores):
    chefe, _ = atores
    cat = categorias.criar(chefe.id, "Bebidas")
    return produtos.criar(chefe.id, cat["id"], "7891000100103", "Agua 500 ml", "3.50", 5)


@pytest.fixture
def suco(atores, agua):
    chefe, _ = atores
    return produtos.criar(chefe.id, agua["categoria_id"], None, "Suco", "6.00", 2)


def contar(chefe, motivo="inventario", **por_produto):
    return svc.contar(chefe.id, motivo, {int(k.removeprefix("p")): v for k, v in por_produto.items()})


def saldo_de(chefe, produto):
    return next(p["quantidade"] for p in svc.saldos(chefe.id, incluir_inativos=True) if p["id"] == produto["id"])


def movimentos_do_banco(banco):
    with banco() as conn:
        return conn.execute("SELECT * FROM estoque_movimento ORDER BY id").fetchall()


# ---- contagem (critério de aceite: ajusta pela diferença e registra motivo)

def test_contagem_ajusta_pela_diferenca_com_motivo_e_responsavel(atores, agua):
    chefe, _ = atores
    primeira = svc.contar(chefe.id, "Primeira contagem", {agua["id"]: 10})
    assert primeira["ajustes"] == 1 and saldo_de(chefe, agua) == 10

    segunda = svc.contar(chefe.id, "Quebra de garrafas", {agua["id"]: 7})
    item = segunda["itens"][0]
    assert (item["saldo_sistema"], item["quantidade_contada"], item["diferenca"]) == (10, 7, -3)
    assert saldo_de(chefe, agua) == 7

    ultimo = svc.historico(chefe.id, agua["id"])[0]
    assert (ultimo["tipo"], ultimo["quantidade"], ultimo["saldo_apos"]) == ("ajuste_inventario", -3, 7)
    assert ultimo["motivo"] == "Quebra de garrafas"
    assert ultimo["responsavel"] == "Chefe"
    assert ultimo["origem"] == f"Inventário #{segunda['inventario']['id']}"


def test_contagem_sem_diferenca_nao_gera_movimento(atores, agua):
    chefe, _ = atores
    svc.contar(chefe.id, "ok", {agua["id"]: 4})
    resultado = svc.contar(chefe.id, "conferencia", {agua["id"]: 4})
    assert resultado["ajustes"] == 0 and len(resultado["itens"]) == 1
    assert len(svc.historico(chefe.id, agua["id"])) == 1


def test_contagem_exige_motivo_e_ao_menos_um_produto(atores, agua):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="motivo"):
        svc.contar(chefe.id, "   ", {agua["id"]: 3})
    with pytest.raises(RegraDeNegocio, match="pelo menos um"):
        svc.contar(chefe.id, "x", {})
    with pytest.raises(RegraDeNegocio, match="inteiro"):
        svc.contar(chefe.id, "x", {agua["id"]: "abc"})
    with pytest.raises(RegraDeNegocio, match="entre 0"):
        svc.contar(chefe.id, "x", {agua["id"]: -1})
    assert saldo_de(chefe, agua) == 0 and svc.historico(chefe.id) == []


def test_contagem_e_tudo_ou_nada(atores, agua):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="não existe"):
        svc.contar(chefe.id, "x", {agua["id"]: 5, 99999: 1})
    assert saldo_de(chefe, agua) == 0
    with db.transacao() as conn:
        assert conn.execute("SELECT count(*) AS n FROM inventario").fetchone()["n"] == 0


def test_contagem_de_varios_produtos(atores, agua, suco):
    chefe, _ = atores
    resultado = svc.contar(chefe.id, "geral", {suco["id"]: 2, agua["id"]: 8})
    assert resultado["ajustes"] == 2
    assert (saldo_de(chefe, agua), saldo_de(chefe, suco)) == (8, 2)
    # os dois ajustes compartilham o mesmo instante e a mesma origem
    movs = svc.historico(chefe.id)
    assert len({m["criado_em"] for m in movs}) == 1 and len({m["inventario_id"] for m in movs}) == 1


# ---- movimento inválido não altera o saldo

def test_saida_maior_que_o_saldo_e_recusada_sem_alterar(atores, agua, banco):
    chefe, _ = atores
    svc.contar(chefe.id, "inicial", {agua["id"]: 10})
    inv = svc.contar(chefe.id, "outra", {agua["id"]: 10})["inventario"]["id"]
    with pytest.raises(RegraDeNegocio, match="Estoque insuficiente de Agua 500 ml: disponível 10, pedido 11"):
        with db.transacao() as conn:
            svc.registrar_movimento_na_transacao(conn, chefe.id, agua["id"], "ajuste_inventario", -11, inv, motivo="teste")
    assert saldo_de(chefe, agua) == 10
    assert len(movimentos_do_banco(banco)) == 1  # só o ajuste da contagem inicial


def test_falha_no_segundo_item_desfaz_o_primeiro(atores, agua, suco, banco):
    chefe, _ = atores
    inv = svc.contar(chefe.id, "inicial", {agua["id"]: 10, suco["id"]: 1})["inventario"]["id"]
    with pytest.raises(RegraDeNegocio, match="Suco"):
        with db.transacao() as conn:
            svc.registrar_movimentos_na_transacao(
                conn, chefe.id, "ajuste_inventario", [(suco["id"], -5), (agua["id"], -3)], inv, motivo="teste",
            )
    assert (saldo_de(chefe, agua), saldo_de(chefe, suco)) == (10, 1)
    assert len(movimentos_do_banco(banco)) == 2


@pytest.mark.parametrize("tipo, quantidade, origem, motivo, mensagem", [
    ("inexistente", 1, 1, None, "Tipo de movimento"),
    ("entrada_compra", 0, 1, None, "diferente de zero"),
    ("entrada_compra", 1.5, 1, None, "inteiro"),
    ("entrada_compra", True, 1, None, "inteiro"),
    ("entrada_compra", -2, 1, None, "positiva"),
    ("saida_venda", 2, 1, None, "negativa"),
    ("entrada_cancelamento", -1, 1, None, "positiva"),
    ("entrada_compra", 1, None, None, "origem"),
    ("entrada_compra", 1, 0, None, "origem"),
    ("ajuste_inventario", 1, 1, None, "motivo"),
    ("ajuste_inventario", 1, 1, "  ", "motivo"),
])
def test_movimento_invalido_e_recusado_antes_de_tocar_no_banco(atores, agua, banco, tipo, quantidade, origem, motivo, mensagem):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match=mensagem):
        with db.transacao() as conn:
            svc.registrar_movimento_na_transacao(conn, chefe.id, agua["id"], tipo, quantidade, origem, motivo=motivo)
    assert saldo_de(chefe, agua) == 0 and movimentos_do_banco(banco) == []


def test_produto_inexistente_e_recusado(atores):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="Produto não encontrado"):
        with db.transacao() as conn:
            svc.registrar_movimento_na_transacao(conn, chefe.id, 99999, "ajuste_inventario", 1, 1, motivo="x")


def test_banco_barra_saldo_negativo_mesmo_sem_o_servico(atores, agua, banco):
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            local = svc.local_padrao_id(conn)
            conn.execute("INSERT INTO estoque_saldo (produto_id, local_id, quantidade) VALUES (%s, %s, -1)", (agua["id"], local))


def test_banco_exige_origem_e_motivo_no_ajuste(atores, agua, banco):
    chefe, _ = atores
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco() as conn:
            local = svc.local_padrao_id(conn)
            conn.execute(
                "INSERT INTO estoque_movimento (produto_id, local_id, tipo, quantidade, saldo_apos, motivo, criado_por) "
                "VALUES (%s, %s, 'ajuste_inventario', 1, 1, 'x', %s)",
                (agua["id"], local, chefe.id),
            )


# ---- concorrência (critério de aceite: saídas simultâneas não geram saldo negativo)

def test_saidas_simultaneas_nao_geram_saldo_negativo(atores, agua):
    chefe, _ = atores
    inv = svc.contar(chefe.id, "inicial", {agua["id"]: 10})["inventario"]["id"]

    def retirar(_):
        try:
            with db.transacao() as conn:
                svc.registrar_movimento_na_transacao(conn, chefe.id, agua["id"], "ajuste_inventario", -6, inv, motivo="saida")
            return "ok"
        except RegraDeNegocio:
            return "recusada"

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(retirar, range(4)))
    assert resultados.count("ok") == 1 and resultados.count("recusada") == 3
    assert saldo_de(chefe, agua) == 4


# ---- consultas

def test_saldo_comeca_em_zero_e_destaca_abaixo_do_minimo(atores, agua, suco):
    chefe, _ = atores
    assert {p["nome"]: p["quantidade"] for p in svc.saldos(chefe.id)} == {"Agua 500 ml": 0, "Suco": 0}
    svc.contar(chefe.id, "inicial", {agua["id"]: 5, suco["id"]: 1})  # mínimos: água 5, suco 2
    abaixo = svc.saldos(chefe.id, somente_abaixo_minimo=True)
    assert [p["nome"] for p in abaixo] == ["Suco"]  # água == mínimo não está abaixo


def test_saldos_busca_e_inativos(atores, agua, suco):
    chefe, _ = atores
    assert [p["nome"] for p in svc.saldos(chefe.id, "suc")] == ["Suco"]
    assert [p["nome"] for p in svc.saldos(chefe.id, agua["codigo_barras"])] == ["Agua 500 ml"]
    produtos.definir_ativo(chefe.id, suco["id"], False)
    assert [p["nome"] for p in svc.saldos(chefe.id)] == ["Agua 500 ml"]
    assert len(svc.saldos(chefe.id, incluir_inativos=True)) == 2


def test_historico_filtra_por_produto_e_ordena_do_mais_recente(atores, agua, suco):
    chefe, _ = atores
    svc.contar(chefe.id, "a", {agua["id"]: 3, suco["id"]: 4})
    svc.contar(chefe.id, "b", {agua["id"]: 9})
    so_agua = svc.historico(chefe.id, agua["id"])
    assert [m["saldo_apos"] for m in so_agua] == [9, 3]
    assert len(svc.historico(chefe.id)) == 3
    assert len(svc.historico(chefe.id, limite=1)) == 1


# ---- relógio (D2/G6)

def test_movimento_grava_o_momento_do_relogio_da_loja(atores, agua):
    chefe, _ = atores
    with relogio.congelado(datetime(2026, 11, 20, 22, 30)):  # 22h30 em Recife já é o dia seguinte em UTC
        svc.contar(chefe.id, "retroativa", {agua["id"]: 5})
        assert relogio.hoje().isoformat() == "2026-11-20"
    mov = svc.historico(chefe.id, agua["id"])[0]
    assert mov["criado_em"].astimezone(relogio.FUSO).strftime("%Y-%m-%d %H:%M") == "2026-11-20 22:30"
    assert relogio.agora().tzinfo is not None


# ---- autorização

def test_operador_nao_acessa_estoque(atores, agua):
    _, op = atores
    with pytest.raises(AcessoNegado):
        svc.saldos(op.id)
    with pytest.raises(AcessoNegado):
        svc.historico(op.id)
    with pytest.raises(AcessoNegado):
        svc.contar(op.id, "x", {agua["id"]: 1})


def test_contagem_nao_grava_nada_quando_nao_autorizada(atores, agua, banco):
    _, op = atores
    with pytest.raises(AcessoNegado):
        svc.contar(op.id, "x", {agua["id"]: 1})
    with banco() as conn:
        assert conn.execute("SELECT count(*) AS n FROM inventario").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM estoque_saldo").fetchone()["n"] == 0


def test_produto_com_estoque_nao_e_removido_apenas_inativado(atores, agua):
    chefe, _ = atores
    svc.contar(chefe.id, "inicial", {agua["id"]: 1})
    with pytest.raises(RegraDeNegocio, match="Inative"):
        produtos.remover(chefe.id, agua["id"])
