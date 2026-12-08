from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest

from kaxa import relogio
from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import caixa, categorias, estoque, parceiros, produtos
from kaxa.services import compras as svc_compras
from kaxa.services import usuarios as svc_usuarios
from kaxa.services import vendas as svc

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def agua(atores):
    """Água a R$ 8,00 com 10 unidades compradas a R$ 5,00 (o custo atual passa a ser 5,00)."""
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


def esperado(op, sessao):
    return caixa.resumo(op.id, sessao["id"])["esperado"]


def vender(op, sessao, produto, quantidade=2, meio="dinheiro", recebido="20", chave=None, **extra):
    return svc.finalizar(
        op.id, sessao["id"], [(produto["id"], quantidade)], meio, chave or svc.nova_chave(),
        recebido if meio == "dinheiro" else None, **extra,
    )


# ---- criterio de aceite: dinheiro

def test_venda_de_2_a_8_em_dinheiro_com_20_gera_troco_4_estoque_8_e_gaveta_56(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)

    assert venda["total"] == Decimal("16.00") and venda["status"] == "concluida" and venda["repetida"] is False
    assert venda["pagamento"]["meio"] == "dinheiro"
    assert venda["pagamento"]["valor_recebido"] == Decimal("20.00") and venda["pagamento"]["troco"] == Decimal("4.00")
    assert saldo(chefe, agua) == 8
    assert esperado(op, sessao) == Decimal("56.00")
    # preço e custo históricos congelados no item
    item = venda["itens"][0]
    assert (item["quantidade"], item["preco_unitario"], item["custo_unitario"], item["subtotal"]) == (
        2, Decimal("8.00"), Decimal("5.00"), Decimal("16.00"))
    # título a receber já liquidado, com a baixa do mesmo valor
    assert venda["titulo"]["tipo"] == "receber" and venda["titulo"]["status"] == "liquidado"
    assert venda["titulo"]["valor"] == Decimal("16.00")
    assert contagem(banco, "titulo_baixa", f"titulo_id = {venda['titulo']['id']} AND tipo = 'baixa' AND valor = 16") == 1
    # movimento de estoque aponta para a venda e guarda o saldo depois dele
    with banco() as conn:
        mov = conn.execute("SELECT * FROM estoque_movimento WHERE venda_id = %s", (venda["id"],)).fetchone()
    assert (mov["tipo"], mov["quantidade"], mov["saldo_apos"]) == ("saida_venda", -2, 8)


def test_dinheiro_exato_nao_gera_troco(atores, agua, sessao):
    _, op = atores
    assert vender(op, sessao, agua, 1, recebido="8")["pagamento"]["troco"] == Decimal("0.00")


@pytest.mark.parametrize("recebido, mensagem", [("15", "menor que o total"), (None, "valor recebido"), ("", "valor recebido"), ("abc", "em reais")])
def test_dinheiro_exige_valor_recebido_suficiente(atores, agua, sessao, banco, recebido, mensagem):
    chefe, op = atores
    with pytest.raises(RegraDeNegocio, match=mensagem):
        svc.finalizar(op.id, sessao["id"], [(agua["id"], 2)], "dinheiro", svc.nova_chave(), recebido)
    assert contagem(banco, "venda") == 0 and saldo(chefe, agua) == 10 and esperado(op, sessao) == Decimal("40.00")


# ---- Pix e cartão ficam fora da gaveta

def test_pix_fica_fora_da_gaveta_e_nasce_liquidado(atores, agua, sessao):
    chefe, op = atores
    venda = vender(op, sessao, agua, 2, "pix", referencia="E2E123")
    assert venda["pagamento"]["valor_recebido"] is None and venda["pagamento"]["referencia"] == "E2E123"
    assert venda["titulo"]["status"] == "liquidado"
    assert saldo(chefe, agua) == 8 and esperado(op, sessao) == Decimal("40.00")


def test_cartao_fica_fora_da_gaveta_e_o_titulo_fica_a_receber(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua, 2, "cartao")
    assert venda["titulo"]["status"] == "aberto"
    assert contagem(banco, "titulo_baixa", f"titulo_id = {venda['titulo']['id']}") == 0
    assert saldo(chefe, agua) == 8 and esperado(op, sessao) == Decimal("40.00")


def test_valor_recebido_so_vale_para_dinheiro(atores, agua, sessao):
    _, op = atores
    venda = svc.finalizar(op.id, sessao["id"], [(agua["id"], 1)], "pix", svc.nova_chave(), "100")
    assert venda["pagamento"]["valor_recebido"] is None


def test_meio_de_pagamento_invalido_e_recusado(atores, agua, sessao, banco):
    _, op = atores
    for meio in ("cheque", "", None):
        with pytest.raises(RegraDeNegocio, match="meio de pagamento"):
            svc.finalizar(op.id, sessao["id"], [(agua["id"], 1)], meio, svc.nova_chave())
    assert contagem(banco, "venda") == 0


# ---- estoque, reenvio e efeitos parciais

def test_estoque_insuficiente_nao_deixa_efeito_parcial(atores, agua, sessao, banco):
    chefe, op = atores
    vender(op, sessao, agua)  # saldo 8
    antes = {t: contagem(banco, t) for t in ("venda", "venda_item", "pagamento", "titulo", "titulo_baixa", "estoque_movimento", "caixa_movimento")}
    with pytest.raises(RegraDeNegocio, match="Estoque insuficiente"):
        vender(op, sessao, agua, 9, recebido="100")
    depois = {t: contagem(banco, t) for t in antes}
    assert depois == antes
    assert saldo(chefe, agua) == 8 and esperado(op, sessao) == Decimal("56.00")


def test_falha_no_meio_da_venda_desfaz_tudo(atores, agua, sessao, banco, monkeypatch):
    chefe, op = atores
    antes = {t: contagem(banco, t) for t in ("venda", "pagamento", "titulo", "estoque_movimento", "caixa_movimento")}

    def falha(*args, **kwargs):
        raise RuntimeError("falha no financeiro")

    monkeypatch.setattr(svc.financeiro, "criar_titulo_na_transacao", falha)
    with pytest.raises(RuntimeError):
        vender(op, sessao, agua)
    assert {t: contagem(banco, t) for t in antes} == antes
    assert saldo(chefe, agua) == 10 and esperado(op, sessao) == Decimal("40.00")


def test_reenviar_a_mesma_venda_devolve_a_original_sem_duplicar(atores, agua, sessao, banco):
    chefe, op = atores
    chave = svc.nova_chave()
    primeira = vender(op, sessao, agua, chave=chave)
    segunda = vender(op, sessao, agua, chave=chave)
    assert segunda["id"] == primeira["id"] and segunda["repetida"] is True
    assert contagem(banco, "venda") == 1 and contagem(banco, "titulo", "venda_id IS NOT NULL") == 1
    assert saldo(chefe, agua) == 8 and esperado(op, sessao) == Decimal("56.00")


def test_a_chave_aceita_texto_e_recusa_lixo(atores, agua, sessao):
    _, op = atores
    chave = svc.nova_chave()
    assert vender(op, sessao, agua, 1, recebido="8", chave=str(chave))["id"] == vender(op, sessao, agua, 1, recebido="8", chave=chave)["id"]
    with pytest.raises(RegraDeNegocio, match="Chave"):
        vender(op, sessao, agua, 1, recebido="8", chave="nao-e-uuid")


def test_reenvios_simultaneos_criam_uma_venda_so(atores, agua, sessao, banco):
    chefe, op = atores
    chave = svc.nova_chave()

    def tentar(_):
        return vender(op, sessao, agua, 2, chave=chave)["id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(tentar, range(4)))
    assert len(set(ids)) == 1 and contagem(banco, "venda") == 1
    assert saldo(chefe, agua) == 8 and esperado(op, sessao) == Decimal("56.00")


def test_vendas_simultaneas_nunca_deixam_o_estoque_negativo(atores, agua, sessao, banco):
    chefe, op = atores

    def tentar(_):
        try:
            vender(op, sessao, agua, 4, recebido="100")
            return "ok"
        except RegraDeNegocio:
            return "recusada"

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(tentar, range(4)))
    assert resultados.count("ok") == 2 and resultados.count("recusada") == 2  # 10 unidades: cabem duas vendas de 4
    assert saldo(chefe, agua) == 2 and contagem(banco, "venda") == 2


# ---- validações do carrinho

def test_caixa_fechado_ou_inexistente_recusa_a_venda(atores, agua, sessao, banco):
    chefe, op = atores
    caixa.fechar(op.id, sessao["id"], "40")
    with pytest.raises(RegraDeNegocio, match="fechado"):
        vender(op, sessao, agua)
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.finalizar(op.id, 999999, [(agua["id"], 1)], "pix", svc.nova_chave())
    assert contagem(banco, "venda") == 0 and saldo(chefe, agua) == 10


@pytest.mark.parametrize("itens, mensagem", [
    ([], "ao menos um item"),
    (None, "ao menos um item"),
    ([(1, 0)], "maior que zero"),
    ([(1, -2)], "entre 0"),
    ([(1, "x")], "inteiro"),
    ([(999999, 1)], "Produto não encontrado"),
    ([("a", 1)], "Carrinho inválido"),
    ([(True, 1)], "Carrinho inválido"),
    ([1], "Carrinho inválido"),
])
def test_carrinho_invalido_e_recusado(atores, agua, sessao, banco, itens, mensagem):
    _, op = atores
    # o id do produto real é 1 (banco recém-truncado com RESTART IDENTITY)
    with pytest.raises(RegraDeNegocio, match=mensagem):
        svc.finalizar(op.id, sessao["id"], itens, "pix", svc.nova_chave())
    assert contagem(banco, "venda") == 0


def test_produto_inativo_nao_vende(atores, agua, sessao, banco):
    chefe, op = atores
    produtos.definir_ativo(chefe.id, agua["id"], False)
    with pytest.raises(RegraDeNegocio, match="inativo"):
        vender(op, sessao, agua)
    assert contagem(banco, "venda") == 0


def test_o_mesmo_produto_repetido_soma_as_quantidades(atores, agua, sessao):
    chefe, op = atores
    venda = svc.finalizar(op.id, sessao["id"], [(agua["id"], 1), (agua["id"], 2)], "pix", svc.nova_chave())
    assert len(venda["itens"]) == 1 and venda["itens"][0]["quantidade"] == 3 and venda["total"] == Decimal("24.00")
    assert saldo(chefe, agua) == 7


def test_o_preco_vem_do_cadastro_e_o_custo_nulo_fica_nulo(atores, agua, sessao):
    chefe, op = atores
    cat = agua["categoria_id"]
    sem_custo = produtos.criar(chefe.id, cat, None, "Bala", "1.50", 0)
    estoque.contar(chefe.id, "carga", {sem_custo["id"]: 10})
    venda = svc.finalizar(op.id, sessao["id"], [(sem_custo["id"], 2)], "pix", svc.nova_chave())
    assert venda["total"] == Decimal("3.00") and venda["itens"][0]["custo_unitario"] is None


def test_preco_novo_nao_muda_a_venda_antiga(atores, agua, sessao):
    chefe, op = atores
    venda = vender(op, sessao, agua, 1, recebido="8")
    produtos.atualizar(chefe.id, agua["id"], agua["categoria_id"], agua["codigo_barras"], agua["nome"], "9.50", 5, "4.00")
    assert svc.obter(op.id, venda["id"])["itens"][0]["preco_unitario"] == Decimal("8.00")


def test_cliente_opcional_e_validado(atores, agua, sessao):
    chefe, op = atores
    cliente = parceiros.criar(chefe.id, "cliente", "Maria")
    venda = vender(op, sessao, agua, 1, "pix", cliente_id=cliente["id"])
    assert venda["cliente_id"] == cliente["id"] and venda["cliente_nome"] == "Maria"
    assert venda["titulo"]["cliente_id"] == cliente["id"]
    with pytest.raises(RegraDeNegocio, match="Cliente não encontrado"):
        vender(op, sessao, agua, 1, "pix", cliente_id=999999)
    parceiros.definir_ativo(chefe.id, "cliente", cliente["id"], False)
    with pytest.raises(RegraDeNegocio, match="inativo"):
        vender(op, sessao, agua, 1, "pix", cliente_id=cliente["id"])


def test_operador_e_gestor_vendem_sem_perfil_de_estoque(atores, agua, sessao):
    chefe, op = atores
    assert vender(op, sessao, agua, 1, recebido="8")["criado_por"] == op.id  # o operador não tem Funcao.ESTOQUE
    assert vender(chefe, sessao, agua, 1, recebido="8")["criado_por"] == chefe.id


# ---- cancelamento

def test_cancelar_venda_em_dinheiro_repoe_estoque_devolve_a_gaveta_e_estorna(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)
    cancelada = svc.cancelar(chefe.id, venda["id"], "Cliente desistiu", reembolso_confirmado=True)

    assert cancelada["status"] == "cancelada"
    assert saldo(chefe, agua) == 10
    assert esperado(op, sessao) == Decimal("40.00")
    assert cancelada["titulo"]["status"] == "estornado"
    cancelamento = cancelada["cancelamento"]
    assert cancelamento["motivo"] == "Cliente desistiu" and cancelamento["reembolso_confirmado_por"] == chefe.id
    with banco() as conn:
        estorno = conn.execute("SELECT * FROM titulo_baixa WHERE titulo_id = %s AND tipo = 'estorno'", (venda["titulo"]["id"],)).fetchone()
        devolucao = conn.execute("SELECT * FROM caixa_movimento WHERE tipo = 'devolucao_dinheiro'").fetchone()
        reposicao = conn.execute("SELECT * FROM estoque_movimento WHERE tipo = 'entrada_cancelamento'").fetchone()
    assert estorno["valor"] == Decimal("16.00") and estorno["venda_cancelamento_id"] == cancelamento["id"]
    assert devolucao["valor"] == Decimal("-16.00") and devolucao["venda_cancelamento_id"] == cancelamento["id"]
    assert (reposicao["quantidade"], reposicao["saldo_apos"], reposicao["venda_cancelamento_id"]) == (2, 10, cancelamento["id"])
    # a venda original e seus itens ficam preservados
    assert svc.obter(chefe.id, venda["id"])["itens"][0]["quantidade"] == 2


def test_cancelar_exige_reembolso_confirmado_quando_ja_recebido(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua, 2, "pix")
    with pytest.raises(RegraDeNegocio, match="devolvido ao cliente"):
        svc.cancelar(chefe.id, venda["id"], "Erro de digitação")
    assert svc.obter(chefe.id, venda["id"])["status"] == "concluida" and saldo(chefe, agua) == 8
    assert contagem(banco, "venda_cancelamento") == 0
    assert svc.cancelar(chefe.id, venda["id"], "Erro de digitação", True)["titulo"]["status"] == "estornado"
    assert saldo(chefe, agua) == 10 and esperado(op, sessao) == Decimal("40.00")  # Pix não passou pela gaveta


def test_cancelar_cartao_pendente_cancela_o_titulo_sem_estorno_nem_reembolso(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua, 2, "cartao")
    cancelada = svc.cancelar(chefe.id, venda["id"], "Cartão recusado")
    assert cancelada["titulo"]["status"] == "cancelado"
    assert cancelada["cancelamento"]["reembolso_confirmado_por"] is None
    assert contagem(banco, "titulo_baixa", "tipo = 'estorno'") == 0
    assert saldo(chefe, agua) == 10


def test_nao_cancela_duas_vezes(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)
    svc.cancelar(chefe.id, venda["id"], "Desistência", True)
    with pytest.raises(RegraDeNegocio, match="já foi cancelada"):
        svc.cancelar(chefe.id, venda["id"], "Desistência", True)
    assert saldo(chefe, agua) == 10 and esperado(op, sessao) == Decimal("40.00")
    assert contagem(banco, "venda_cancelamento") == 1 and contagem(banco, "estoque_movimento", "tipo = 'entrada_cancelamento'") == 1


def test_cancelamentos_simultaneos_repoem_uma_vez(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)

    def tentar(_):
        try:
            svc.cancelar(chefe.id, venda["id"], "Desistência", True)
            return "ok"
        except RegraDeNegocio:
            return "recusada"

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(tentar, range(4)))
    assert resultados.count("ok") == 1
    assert saldo(chefe, agua) == 10 and esperado(op, sessao) == Decimal("40.00")


def test_cancelar_exige_motivo_e_perfil_de_gestor(atores, agua, sessao):
    chefe, op = atores
    venda = vender(op, sessao, agua)
    with pytest.raises(AcessoNegado):
        svc.cancelar(op.id, venda["id"], "Desistência", True)
    for motivo in ("", "   ", None):
        with pytest.raises(RegraDeNegocio, match="motivo"):
            svc.cancelar(chefe.id, venda["id"], motivo, True)
    with pytest.raises(RegraDeNegocio, match="não encontrada"):
        svc.cancelar(chefe.id, 999999, "x", True)
    assert svc.obter(chefe.id, venda["id"])["status"] == "concluida"


def test_so_cancela_no_turno_em_que_a_venda_ocorreu(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)
    caixa.fechar(op.id, sessao["id"], "56")
    novo = caixa.abrir(op.id, "0")
    with pytest.raises(RegraDeNegocio, match="turno de caixa em que ocorreu"):
        svc.cancelar(chefe.id, venda["id"], "Tarde demais", True)
    assert svc.obter(chefe.id, venda["id"])["status"] == "concluida" and saldo(chefe, agua) == 8
    assert esperado(op, novo) == Decimal("0.00")


def test_depois_de_cancelar_o_estoque_volta_a_ficar_disponivel(atores, agua, sessao):
    chefe, op = atores
    venda = vender(op, sessao, agua, 10, recebido="80")
    with pytest.raises(RegraDeNegocio, match="Estoque insuficiente"):
        vender(op, sessao, agua, 1, recebido="8")
    svc.cancelar(chefe.id, venda["id"], "Desistência", True)
    assert vender(op, sessao, agua, 10, recebido="80")["status"] == "concluida"


# ---- consultas

def test_buscar_produtos_mostra_preco_e_saldo_e_so_ativos(atores, agua, sessao):
    chefe, op = atores
    achado = svc.buscar_produtos(op.id, "agua")
    assert [(p["nome"], p["preco_venda"], p["saldo"]) for p in achado] == [("Agua 500 ml", Decimal("8.00"), 10)]
    assert svc.buscar_produtos(op.id, "7891000100103")[0]["id"] == agua["id"]  # código de barras
    assert svc.buscar_produtos(op.id, str(agua["codigo"]))[0]["id"] == agua["id"]  # código interno
    produtos.definir_ativo(chefe.id, agua["id"], False)
    assert svc.buscar_produtos(op.id, "agua") == []


def test_operador_lista_so_as_proprias_vendas_com_os_mesmos_filtros(atores, agua, sessao):
    chefe, op = atores
    minha = vender(op, sessao, agua, 1, "pix")
    do_gestor = vender(chefe, sessao, agua, 1, "pix")
    hoje = relogio.hoje()
    assert [v["id"] for v in svc.listar(op.id)] == [minha["id"]]
    assert [v["id"] for v in svc.listar(op.id, hoje, hoje, status="concluida", sessao_id=sessao["id"])] == [minha["id"]]
    assert svc.listar(op.id, hoje + timedelta(days=1), hoje + timedelta(days=2)) == []
    assert [v["id"] for v in svc.listar(chefe.id)] == [do_gestor["id"], minha["id"]]  # o gestor continua vendo tudo


def test_historico_filtra_por_periodo_status_e_sessao(atores, agua, sessao):
    chefe, op = atores
    a = vender(op, sessao, agua, 1, "pix")
    b = vender(op, sessao, agua, 1, "pix")
    svc.cancelar(chefe.id, b["id"], "Desistência", True)
    hoje = relogio.hoje()
    assert [v["id"] for v in svc.listar(chefe.id)] == [b["id"], a["id"]]  # mais recente primeiro
    assert [v["id"] for v in svc.listar(chefe.id, status="concluida")] == [a["id"]]
    assert [v["id"] for v in svc.listar(chefe.id, hoje, hoje)] == [b["id"], a["id"]]
    assert svc.listar(chefe.id, hoje + timedelta(days=1), hoje + timedelta(days=2)) == []
    assert svc.listar(chefe.id, hoje - timedelta(days=5), hoje - timedelta(days=1)) == []
    assert len(svc.listar(chefe.id, sessao_id=sessao["id"])) == 2 and svc.listar(chefe.id, sessao_id=999999) == []
    with pytest.raises(RegraDeNegocio, match="inicial"):
        svc.listar(chefe.id, hoje, hoje - timedelta(days=1))
    with pytest.raises(RegraDeNegocio, match="inválida"):
        svc.listar(chefe.id, status="outra")


def test_resumo_por_meio_separa_dinheiro_pix_e_cartao(atores, agua, sessao):
    chefe, op = atores
    vender(op, sessao, agua, 1, recebido="8")
    vender(op, sessao, agua, 1, "pix")
    vender(op, sessao, agua, 1, "cartao")
    cancelada = vender(op, sessao, agua, 1, "pix")
    svc.cancelar(chefe.id, cancelada["id"], "Desistência", True)
    resumo = {r["meio"]: (r["vendas"], r["total"]) for r in svc.resumo_por_meio(op.id, sessao["id"])}
    assert resumo == {"dinheiro": (1, Decimal("8.00")), "pix": (1, Decimal("8.00")), "cartao": (1, Decimal("8.00"))}


def test_horario_da_venda_vem_do_relogio_da_loja(atores, agua, sessao):
    from datetime import datetime

    _, op = atores
    with relogio.congelado(datetime(2026, 12, 3, 22, 30)):  # 22h30 em Recife já é o dia seguinte em UTC
        venda = vender(op, sessao, agua, 1, recebido="8")
        assert venda["titulo"]["vencimento"].isoformat() == "2026-12-03"
    assert venda["concluida_em"].astimezone(relogio.FUSO).strftime("%d/%m %H:%M") == "03/12 22:30"


# ---- regras no banco (rede de segurança)

def executar(banco, sql, *params):
    with banco() as conn:
        conn.execute(sql, params)


def test_banco_barra_alterar_ou_apagar_venda_itens_e_pagamento(atores, agua, sessao, banco):
    _, op = atores
    venda = vender(op, sessao, agua)
    for sql in (
        "DELETE FROM venda WHERE id = %s",
        "UPDATE venda SET total = 1 WHERE id = %s",
        "UPDATE venda SET status = 'concluida', total = 99 WHERE id = %s",
        "UPDATE venda_item SET quantidade = 9 WHERE venda_id = %s",
        "DELETE FROM venda_item WHERE venda_id = %s",
        "UPDATE pagamento SET valor = 1 WHERE venda_id = %s",
        "DELETE FROM pagamento WHERE venda_id = %s",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            executar(banco, sql, venda["id"])


def test_banco_barra_pagamento_dinheiro_sem_valor_recebido_ou_menor(atores, agua, sessao, banco):
    _, op = atores
    venda = vender(op, sessao, agua, 1, "pix")
    for valor_recebido, meio in ((None, "dinheiro"), (1, "dinheiro"), (10, "pix")):
        with pytest.raises(psycopg.errors.CheckViolation):
            executar(banco, "INSERT INTO pagamento (venda_id, meio, valor, valor_recebido) VALUES (%s, %s, 8, %s)", venda["id"], meio, valor_recebido)
    # um meio por venda: o segundo pagamento da mesma venda é barrado
    with pytest.raises(psycopg.errors.UniqueViolation):
        executar(banco, "INSERT INTO pagamento (venda_id, meio, valor) VALUES (%s, 'pix', 8)", venda["id"])


def test_banco_barra_movimentos_sem_a_origem_certa(atores, agua, sessao, banco):
    chefe, op = atores
    with pytest.raises(psycopg.errors.CheckViolation):  # saída de venda sem venda_id
        executar(banco, """
            INSERT INTO estoque_movimento (produto_id, local_id, tipo, quantidade, saldo_apos, inventario_id, criado_por)
            SELECT %s, id, 'saida_venda', -1, 9, 1, %s FROM local_estoque LIMIT 1""", agua["id"], chefe.id)
    with pytest.raises(psycopg.errors.CheckViolation):  # venda em dinheiro sem venda
        executar(banco, "INSERT INTO caixa_movimento (sessao_id, tipo, valor, criado_por) VALUES (%s, 'venda_dinheiro', 8, %s)", sessao["id"], op.id)
    venda = vender(op, sessao, agua, 1, "pix")
    with pytest.raises(psycopg.errors.CheckViolation):  # suprimento com venda_id
        executar(banco, "INSERT INTO caixa_movimento (sessao_id, tipo, valor, motivo, venda_id, criado_por) VALUES (%s, 'suprimento', 8, 'x', %s, %s)", sessao["id"], venda["id"], op.id)


def test_banco_barra_segunda_entrada_na_gaveta_e_segundo_titulo_da_mesma_venda(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)
    with pytest.raises(psycopg.errors.UniqueViolation):
        executar(banco, "INSERT INTO caixa_movimento (sessao_id, tipo, valor, venda_id, criado_por) VALUES (%s, 'venda_dinheiro', 16, %s, %s)", sessao["id"], venda["id"], op.id)
    with pytest.raises(psycopg.errors.UniqueViolation):
        executar(banco, """
            INSERT INTO titulo (tipo, categoria_financeira_id, descricao, valor, vencimento, venda_id, criado_por)
            SELECT 'receber', id, 'dup', 16, current_date, %s, %s FROM categoria_financeira WHERE nome = 'Venda de mercadorias'""", venda["id"], chefe.id)


def test_banco_barra_titulo_a_pagar_ligado_a_venda(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua, 1, "pix")
    with pytest.raises(psycopg.errors.CheckViolation):
        executar(banco, """
            INSERT INTO titulo (tipo, categoria_financeira_id, descricao, valor, vencimento, venda_id, criado_por)
            SELECT 'pagar', id, 'x', 8, current_date, %s, %s FROM categoria_financeira WHERE nome = 'Aluguel'""", venda["id"], chefe.id)


def test_banco_barra_venda_e_cancelamento_em_sessao_fechada(atores, agua, sessao, banco):
    chefe, op = atores
    venda = vender(op, sessao, agua)
    caixa.fechar(op.id, sessao["id"], "56")
    with pytest.raises(psycopg.errors.CheckViolation, match="não está aberta"):
        executar(banco, "INSERT INTO venda (sessao_id, total, chave_idempotencia, criado_por) VALUES (%s, 8, gen_random_uuid(), %s)", sessao["id"], op.id)
    with pytest.raises(psycopg.errors.CheckViolation, match="durante a sessão"):
        executar(banco, "INSERT INTO venda_cancelamento (venda_id, motivo, cancelado_por) VALUES (%s, 'x', %s)", venda["id"], chefe.id)


def test_banco_barra_total_e_quantidade_invalidos(atores, agua, sessao, banco):
    _, op = atores
    for total in (0, -5):
        with pytest.raises(psycopg.errors.CheckViolation):
            executar(banco, "INSERT INTO venda (sessao_id, total, chave_idempotencia, criado_por) VALUES (%s, %s, gen_random_uuid(), %s)", sessao["id"], total, op.id)
    venda = vender(op, sessao, agua, 1, "pix")
    with pytest.raises(psycopg.errors.CheckViolation):
        executar(banco, "INSERT INTO venda_item (venda_id, produto_id, quantidade, preco_unitario) VALUES (%s, %s, 0, 8)", venda["id"], agua["id"])
