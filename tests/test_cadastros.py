from decimal import Decimal

import psycopg
import pytest

from kaxa.erros import AcessoNegado, RegraDeNegocio
from kaxa.services import categorias, parceiros, produtos
from kaxa.services import usuarios as svc_usuarios

GESTORES = ["chefe@exemplo.com"]


@pytest.fixture
def atores(banco):
    chefe = svc_usuarios.resolver_acesso("sub-chefe", "chefe@exemplo.com", "Chefe", GESTORES)
    svc_usuarios.pre_cadastrar(chefe.id, "op@exemplo.com", "Operadora", "operador")
    op = svc_usuarios.resolver_acesso("sub-op", "op@exemplo.com", "Operadora", GESTORES)
    return chefe, op


@pytest.fixture
def bebidas(atores):
    return categorias.criar(atores[0].id, "Bebidas")


def novo_produto(gestor, categoria, barras="7891000100103", nome="Água 500 ml", preco="3.50", minimo=5):
    return produtos.criar(gestor.id, categoria["id"], barras, nome, preco, minimo)


# ---- categorias

def test_categoria_duplicada_ignora_caixa_e_espacos(atores, bebidas):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio, match="categoria"):
        categorias.criar(chefe.id, "  bebidas ")


def test_categoria_sem_produto_e_removida_e_com_produto_nao(atores, bebidas):
    chefe, _ = atores
    vazia = categorias.criar(chefe.id, "Limpeza")
    categorias.remover(chefe.id, vazia["id"])
    assert [c["nome"] for c in categorias.listar(chefe.id)] == ["Bebidas"]
    novo_produto(chefe, bebidas)
    with pytest.raises(RegraDeNegocio, match="Inative"):
        categorias.remover(chefe.id, bebidas["id"])
    categorias.definir_ativo(chefe.id, bebidas["id"], False)
    assert categorias.listar(chefe.id, incluir_inativas=False) == []


# ---- produtos: unicidade (critério de aceite)

def test_codigo_e_gerado_em_sequencia_a_partir_de_1(atores, bebidas):
    chefe, _ = atores
    assert produtos.proximo_codigo(chefe.id) == 1
    a = novo_produto(chefe, bebidas)
    b = novo_produto(chefe, bebidas, barras=None, nome="Suco")
    assert (a["codigo"], b["codigo"]) == ("1", "2")
    assert produtos.proximo_codigo(chefe.id) == 3


def test_codigo_de_produto_removido_nao_e_reaproveitado(atores, bebidas):
    chefe, _ = atores
    novo_produto(chefe, bebidas)
    ultimo = novo_produto(chefe, bebidas, barras=None, nome="Suco")
    produtos.remover(chefe.id, ultimo["id"])
    assert novo_produto(chefe, bebidas, barras=None, nome="Refri")["codigo"] == "3"


def test_codigo_nao_pode_ser_alterado_nem_pelo_banco(atores, bebidas, banco):
    chefe, _ = atores
    p = novo_produto(chefe, bebidas)
    produtos.atualizar(chefe.id, p["id"], bebidas["id"], p["codigo_barras"], "Água mineral", "4", 1)
    assert produtos.listar(chefe.id)[0]["codigo"] == p["codigo"]
    with banco() as conn:
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation, match="código do produto"):
            conn.execute("UPDATE produto SET codigo = '999' WHERE id = %s", (p["id"],))


def test_codigo_continua_unico_no_banco(atores, bebidas, banco):
    chefe, _ = atores
    p = novo_produto(chefe, bebidas)
    with banco() as conn:
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute("INSERT INTO produto (categoria_id, codigo, nome, preco_venda) VALUES (%s, %s, 'X', 1)", (bebidas["id"], p["codigo"]))


def test_codigo_de_barras_informado_e_unico_mas_vazio_pode_repetir(atores, bebidas):
    chefe, _ = atores
    novo_produto(chefe, bebidas)
    with pytest.raises(RegraDeNegocio, match="código de barras"):
        novo_produto(chefe, bebidas, nome="Outro")
    novo_produto(chefe, bebidas, barras="", nome="Sem código 1")
    novo_produto(chefe, bebidas, barras="  ", nome="Sem código 2")
    assert len(produtos.listar(chefe.id)) == 3


def test_editar_produto_nao_conflita_consigo_mesmo_mas_codigo_de_barras_conflita_com_outro(atores, bebidas):
    chefe, _ = atores
    a = novo_produto(chefe, bebidas)
    b = novo_produto(chefe, bebidas, barras="789", nome="Suco")
    produtos.atualizar(chefe.id, a["id"], bebidas["id"], "7891000100103", "Água mineral", "4,00", 3)
    assert produtos.listar(chefe.id, "mineral")[0]["preco_venda"] == Decimal("4.00")
    with pytest.raises(RegraDeNegocio, match="código de barras"):
        produtos.atualizar(chefe.id, b["id"], bebidas["id"], "7891000100103", "Suco", "5", 0)


@pytest.mark.parametrize("preco", ["0", "-1", "abc", ""])
def test_preco_invalido(atores, bebidas, preco):
    with pytest.raises(RegraDeNegocio):
        novo_produto(atores[0], bebidas, preco=preco)


def test_estoque_minimo_negativo_e_nome_vazio(atores, bebidas):
    chefe, _ = atores
    with pytest.raises(RegraDeNegocio):
        novo_produto(chefe, bebidas, minimo=-1)
    with pytest.raises(RegraDeNegocio):
        novo_produto(chefe, bebidas, nome="  ")


def test_preco_aceita_virgula_e_arredonda_em_centavos(atores, bebidas):
    p = novo_produto(atores[0], bebidas, preco="7,999")
    assert p["preco_venda"] == Decimal("8.00")


# ---- produto inativo / remoção

def test_produto_inativo_nao_e_oferecido_para_venda_mas_continua_cadastrado(atores, bebidas):
    chefe, op = atores
    p = novo_produto(chefe, bebidas)
    assert [r["id"] for r in produtos.buscar_para_venda(op.id, "agua")] == [p["id"]]
    produtos.definir_ativo(chefe.id, p["id"], False)
    assert produtos.buscar_para_venda(op.id, "agua") == []
    assert produtos.buscar_para_venda(op.id, "7891000100103") == []
    assert produtos.buscar_para_venda(op.id, p["codigo"]) == []
    assert produtos.listar(chefe.id)[0]["ativo"] is False
    assert produtos.listar(chefe.id, incluir_inativos=False) == []
    produtos.definir_ativo(chefe.id, p["id"], True)
    assert len(produtos.buscar_para_venda(op.id, "agua")) == 1


def test_busca_por_nome_codigo_e_codigo_de_barras_com_exato_primeiro(atores, bebidas):
    chefe, op = atores
    a = novo_produto(chefe, bebidas)
    b = novo_produto(chefe, bebidas, barras="7891000100110", nome="Água 1 L")
    assert {r["id"] for r in produtos.buscar_para_venda(op.id, "água")} == {a["id"], b["id"]}
    assert produtos.buscar_para_venda(op.id, "7891000100110")[0]["id"] == b["id"]
    assert produtos.buscar_para_venda(op.id, b["codigo"])[0]["id"] == b["id"]  # código exato vem primeiro
    assert produtos.buscar_para_venda(op.id, "%") == []  # curinga é literal


def test_codigo_e_barras_so_casam_por_inteiro_e_texto_busca_so_no_nome(atores, bebidas):
    chefe, op = atores
    novos = [novo_produto(chefe, bebidas, barras=f"789000000000{i}", nome=f"Item {chr(96 + i)}") for i in range(1, 13)]
    p1, p12 = novos[0], novos[11]  # códigos "1" e "12"
    assert [r["id"] for r in produtos.buscar_para_venda(op.id, p1["codigo"])] == [p1["id"]]  # "1" não traz "12"
    assert [r["id"] for r in produtos.buscar_para_venda(op.id, "789000000000")] == []  # trecho de barras não casa
    assert [r["id"] for r in produtos.buscar_para_venda(op.id, p12["codigo_barras"])] == [p12["id"]]
    assert [r["id"] for r in produtos.listar(chefe.id, p1["codigo"])] == [p1["id"]]
    assert produtos.listar(chefe.id, "789000000000") == []
    assert len(produtos.listar(chefe.id, "item")) == 12  # nome continua por trecho
    assert produtos.buscar_para_venda(op.id, "  ") == []


def test_custo_e_opcional_aceita_zero_e_recusa_negativo_ou_texto(atores, bebidas):
    chefe, _ = atores
    sem = novo_produto(chefe, bebidas, barras=None, nome="Sem custo")
    assert sem["custo"] is None
    com = produtos.criar(chefe.id, bebidas["id"], None, "Com custo", "5", 0, "2,50")
    assert com["custo"] == Decimal("2.50")
    assert produtos.criar(chefe.id, bebidas["id"], None, "Brinde", "5", 0, "0")["custo"] == Decimal("0.00")
    for invalido in ("-1", "abc"):
        with pytest.raises(RegraDeNegocio, match="custo"):
            produtos.criar(chefe.id, bebidas["id"], None, "Ruim", "5", 0, invalido)


def test_custo_pode_ser_alterado_e_limpo(atores, bebidas):
    chefe, _ = atores
    p = produtos.criar(chefe.id, bebidas["id"], None, "Água", "5", 0, "2")
    p = produtos.atualizar(chefe.id, p["id"], bebidas["id"], None, "Água", "5", 0, "2,20")
    assert p["custo"] == Decimal("2.20")
    p = produtos.atualizar(chefe.id, p["id"], bebidas["id"], None, "Água", "5", 0, "")
    assert p["custo"] is None


def test_banco_recusa_custo_negativo(atores, bebidas, banco):
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO produto (categoria_id, nome, preco_venda, custo) VALUES (%s, 'A', 1, -1)", (bebidas["id"],))


def test_consulta_do_balcao_expoe_so_o_necessario(atores, bebidas):
    chefe, op = atores
    novo_produto(chefe, bebidas)
    achado = produtos.buscar_para_venda(op.id, "agua")[0]
    assert set(achado) == {"id", "codigo", "codigo_barras", "nome", "preco_venda"}


def test_produto_sem_vinculo_e_removido(atores, bebidas):
    chefe, _ = atores
    p = novo_produto(chefe, bebidas)
    produtos.remover(chefe.id, p["id"])
    assert produtos.listar(chefe.id) == []


def test_produto_com_vinculo_nao_e_removido_so_inativado(atores, bebidas, banco):
    """Simula o histórico das próximas etapas com uma tabela que referencia produto."""
    chefe, _ = atores
    p = novo_produto(chefe, bebidas)
    with banco() as conn:
        conn.execute("CREATE TABLE historico_fake (produto_id bigint NOT NULL REFERENCES produto (id))")
        conn.execute("INSERT INTO historico_fake VALUES (%s)", (p["id"],))
    try:
        with pytest.raises(RegraDeNegocio, match="Inative"):
            produtos.remover(chefe.id, p["id"])
        produtos.definir_ativo(chefe.id, p["id"], False)
        assert produtos.listar(chefe.id)[0]["ativo"] is False
    finally:
        with banco() as conn:
            conn.execute("DROP TABLE historico_fake")


def test_categoria_inativa_nao_recebe_produto_nem_reativa_produto(atores, bebidas):
    chefe, _ = atores
    p = novo_produto(chefe, bebidas)
    produtos.definir_ativo(chefe.id, p["id"], False)
    categorias.definir_ativo(chefe.id, bebidas["id"], False)
    with pytest.raises(RegraDeNegocio, match="categoria"):
        produtos.definir_ativo(chefe.id, p["id"], True)
    with pytest.raises(RegraDeNegocio, match="categoria"):
        novo_produto(chefe, bebidas, barras=None)


# ---- fornecedores e clientes

@pytest.mark.parametrize("tipo", ["fornecedor", "cliente"])
def test_parceiro_normaliza_e_bloqueia_documento_duplicado(atores, tipo):
    chefe, _ = atores
    p = parceiros.criar(chefe.id, tipo, "  Maria   Silva ", "123.456.789-09", "(81) 99999-0000", "Maria@Exemplo.com")
    assert (p["nome"], p["documento"], p["email"]) == ("Maria Silva", "12345678909", "maria@exemplo.com")
    with pytest.raises(RegraDeNegocio, match="documento"):
        parceiros.criar(chefe.id, tipo, "Outra", "12345678909")
    parceiros.criar(chefe.id, tipo, "Sem doc 1")
    parceiros.criar(chefe.id, tipo, "Sem doc 2", "")  # documento opcional repetível


@pytest.mark.parametrize("dados", [
    {"nome": ""}, {"nome": "A", "documento": "123"}, {"nome": "A", "email": "sem-arroba"},
])
def test_parceiro_invalido(atores, dados):
    with pytest.raises(RegraDeNegocio):
        parceiros.criar(atores[0].id, "cliente", **dados)


def test_fornecedor_e_cliente_sao_independentes(atores):
    chefe, _ = atores
    parceiros.criar(chefe.id, "fornecedor", "Distribuidora X", "11222333000181")
    parceiros.criar(chefe.id, "cliente", "Cliente Y", "11222333000181")  # mesmo documento em tabelas distintas
    assert len(parceiros.listar(chefe.id, "fornecedor")) == 1
    assert len(parceiros.listar(chefe.id, "cliente")) == 1


def test_parceiro_atualizar_inativar_remover(atores):
    chefe, op = atores
    c = parceiros.criar(chefe.id, "cliente", "Joana")
    parceiros.atualizar(chefe.id, "cliente", c["id"], "Joana Souza", "52998224725")
    assert parceiros.listar(chefe.id, "cliente", "souza")[0]["documento"] == "52998224725"
    assert [r["id"] for r in parceiros.buscar_clientes_para_venda(op.id, "joana")] == [c["id"]]
    parceiros.definir_ativo(chefe.id, "cliente", c["id"], False)
    assert parceiros.buscar_clientes_para_venda(op.id, "joana") == []
    parceiros.remover(chefe.id, "cliente", c["id"])
    assert parceiros.listar(chefe.id, "cliente") == []


def test_tipo_de_parceiro_fora_da_lista_e_rejeitado(atores):
    with pytest.raises(ValueError):
        parceiros.listar(atores[0].id, "usuario; DROP TABLE usuario")


# ---- permissões

def test_operador_nao_mantem_cadastros_mas_consulta_para_o_pdv(atores, bebidas):
    chefe, op = atores
    p = novo_produto(chefe, bebidas)
    with pytest.raises(AcessoNegado):
        categorias.criar(op.id, "Nova")
    with pytest.raises(AcessoNegado):
        produtos.criar(op.id, bebidas["id"], None, "X", "1")
    with pytest.raises(AcessoNegado):
        produtos.listar(op.id)
    with pytest.raises(AcessoNegado):
        produtos.proximo_codigo(op.id)
    with pytest.raises(AcessoNegado):
        produtos.atualizar(op.id, p["id"], bebidas["id"], None, "X", "1")
    with pytest.raises(AcessoNegado):
        produtos.remover(op.id, p["id"])
    with pytest.raises(AcessoNegado):
        parceiros.criar(op.id, "fornecedor", "F")
    with pytest.raises(AcessoNegado):
        parceiros.listar(op.id, "cliente")
    assert produtos.buscar_para_venda(op.id, "agua")


def test_usuario_desativado_perde_a_consulta_do_pdv(atores, bebidas):
    chefe, op = atores
    novo_produto(chefe, bebidas)
    svc_usuarios.definir_status(chefe.id, op.id, "inativo")
    with pytest.raises(AcessoNegado):
        produtos.buscar_para_venda(op.id, "agua")


# ---- restrições direto no banco

def test_banco_rejeita_dados_invalidos_sem_passar_pelo_servico(atores, bebidas, banco):
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO produto (categoria_id, codigo, nome, preco_venda) VALUES (%s, 'A', 'A', 0)", (bebidas["id"],))
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO produto (categoria_id, codigo, nome, preco_venda, estoque_minimo) VALUES (%s, 'A', 'A', 1, -1)", (bebidas["id"],))
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO cliente (nome, documento) VALUES ('A', '12')")
    with banco() as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO produto (categoria_id, codigo, codigo_barras, nome, preco_venda) VALUES (%s, 'A', '', 'A', 1)", (bebidas["id"],))


def test_busca_ignora_acentos_e_caixa(atores, bebidas):
    chefe, op = atores
    novo_produto(chefe, bebidas, nome="Pipoca Gravatá")
    assert len(produtos.buscar_para_venda(op.id, "gravata")) == 1
    assert len(produtos.buscar_para_venda(op.id, "GRAVATÁ")) == 1
    assert len(produtos.listar(chefe.id, "pipoca gravatá")) == 1
    assert len(produtos.listar(chefe.id, "pipoca gravatas")) == 0
    assert len(produtos.listar(chefe.id, "gravata")) == 1
    parceiros.criar(chefe.id, "cliente", "José Conceição")
    assert len(parceiros.buscar_clientes_para_venda(op.id, "jose conceicao")) == 1
    assert len(parceiros.listar(chefe.id, "cliente", "CONCEIÇÃO")) == 1


def test_nomes_sao_gravados_sem_acento_e_acento_nao_gera_duplicidade(atores, bebidas):
    chefe, _ = atores
    assert novo_produto(chefe, bebidas, nome="Água Mineral")["nome"] == "Agua Mineral"
    assert parceiros.criar(chefe.id, "cliente", "José Conceição")["nome"] == "Jose Conceicao"
    assert categorias.criar(chefe.id, "Pão Doce")["nome"] == "Pao Doce"
    with pytest.raises(RegraDeNegocio):
        categorias.criar(chefe.id, "PAO DOCE")
    with pytest.raises(RegraDeNegocio):
        categorias.criar(chefe.id, "Pão  doce")
