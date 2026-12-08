"""Matriz de acesso e validação reutilizável de autorização.

Login só confirma a identidade. Toda função de negócio chama `exigir()` com a
transação em andamento antes de ler ou alterar dados protegidos. A consulta ao
banco é feita a cada chamada: desativar um usuário bloqueia a operação seguinte.
"""
from enum import Enum

from kaxa.erros import AcessoNegado
from kaxa.repositories import usuarios as repo

GESTOR = "gestor"
OPERADOR = "operador"


class Funcao(str, Enum):
    USUARIOS = "usuarios"            # provisionar, ativar, desativar, trocar perfil
    CADASTROS = "cadastros"          # produtos, categorias, fornecedores, clientes
    CONSULTA_PDV = "consulta_pdv"    # buscar produto ativo e preço no balcão
    ESTOQUE = "estoque"              # saldo, histórico, inventário
    COMPRAS = "compras"              # compra, recebimento
    CAIXA = "caixa"                  # abrir, suprimento, sangria, fechar
    VENDA = "venda"                  # vender, pedido/orçamento, comprovante
    CANCELAR_VENDA = "cancelar_venda"
    HISTORICO_VENDAS = "historico_vendas"  # ver as vendas de todos; sem ela (operador) só as próprias
    FINANCEIRO = "financeiro"        # títulos, baixas, estornos, fluxo
    DASHBOARD = "dashboard"          # indicadores da 2ª VA


MATRIZ: dict[Funcao, frozenset[str]] = {
    Funcao.USUARIOS: frozenset({GESTOR}),
    Funcao.CADASTROS: frozenset({GESTOR}),
    Funcao.CONSULTA_PDV: frozenset({GESTOR, OPERADOR}),
    Funcao.ESTOQUE: frozenset({GESTOR}),
    Funcao.COMPRAS: frozenset({GESTOR}),
    Funcao.CAIXA: frozenset({GESTOR, OPERADOR}),
    Funcao.VENDA: frozenset({GESTOR, OPERADOR}),
    Funcao.CANCELAR_VENDA: frozenset({GESTOR}),
    Funcao.HISTORICO_VENDAS: frozenset({GESTOR}),
    Funcao.FINANCEIRO: frozenset({GESTOR}),
    Funcao.DASHBOARD: frozenset({GESTOR}),
}


def perfil_pode(perfil: str, funcao: Funcao) -> bool:
    return perfil in MATRIZ[funcao]


def exigir(conn, usuario_id: int | None, funcao: Funcao) -> dict:
    """Confirma, na transação atual, que o usuário está ativo e o perfil permite a função.

    Devolve a linha do usuário; use `id` dela nas colunas `*_por` dos eventos.
    """
    if usuario_id is None:
        raise AcessoNegado("Usuário não identificado.")
    usuario = repo.por_id(conn, usuario_id)
    if usuario is None or usuario["status"] != "ativo":
        raise AcessoNegado("Usuário sem acesso ativo.")
    if not perfil_pode(usuario["perfil"], funcao):
        raise AcessoNegado("Seu perfil não tem permissão para esta operação.")
    return usuario
