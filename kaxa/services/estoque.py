"""Estoque: saldo por produto e local, histórico de movimentos e inventário por contagem.

Convenção de serviços do projeto:
- função pública (`saldos`, `historico`, `contar`): abre a transação, chama `permissoes.exigir` e delega;
- função `*_na_transacao`: recebe a transação do chamador, NÃO autoriza (quem chama já autorizou a
  própria função) e nunca é chamada por página. É o que compras e vendas usam para lançar
  entradas e saídas: o movimento confirma ou desfaz junto com a operação que o originou.
"""
from kaxa import db, permissoes, relogio, validacao
from kaxa.erros import RegraDeNegocio
from kaxa.permissoes import Funcao
from kaxa.repositories import estoque as repo
from kaxa.repositories import produtos as repo_produtos

# tipo -> (coluna de origem em estoque_movimento, sinal exigido: +1 entra, -1 sai, 0 qualquer)
_TIPOS = {
    "entrada_compra": ("compra_id", 1),
    "saida_venda": ("venda_id", -1),
    "entrada_cancelamento": ("venda_cancelamento_id", 1),
    "ajuste_inventario": ("inventario_id", 0),
}
ROTULO_ORIGEM = {
    "compra_id": "Compra",
    "venda_id": "Venda",
    "venda_cancelamento_id": "Cancelamento da venda",
    "inventario_id": "Inventário",
}


def local_padrao_id(conn) -> int:
    return repo.local_padrao(conn)["id"]


def _local(conn, local_id: int | None) -> int:
    if local_id is None:
        return local_padrao_id(conn)
    local = repo.local_por_id(conn, local_id)
    if local is None or not local["ativo"]:
        raise RegraDeNegocio("Local de estoque não encontrado ou inativo.")
    return local["id"]


def _validar_movimento(tipo: str, quantidade, origem_id, motivo) -> tuple[str, str | None]:
    """Valida tudo o que não depende do banco, antes de tocar no saldo. Devolve (coluna de origem, motivo)."""
    if tipo not in _TIPOS:
        raise RegraDeNegocio("Tipo de movimento de estoque inválido.")
    coluna, sinal = _TIPOS[tipo]
    if isinstance(quantidade, bool) or not isinstance(quantidade, int) or quantidade == 0:
        raise RegraDeNegocio("A quantidade do movimento deve ser um inteiro diferente de zero.")
    if (sinal > 0 and quantidade < 0) or (sinal < 0 and quantidade > 0):
        raise RegraDeNegocio("Entrada deve ter quantidade positiva e saída, negativa.")
    if isinstance(origem_id, bool) or not isinstance(origem_id, int) or origem_id <= 0:
        raise RegraDeNegocio("Todo movimento de estoque precisa de uma origem.")
    if tipo == "ajuste_inventario":
        motivo = validacao.texto_obrigatorio(motivo, "o motivo do ajuste", 200)
    else:
        motivo = validacao.texto_opcional(motivo, "o motivo", 200)
    return coluna, motivo


def registrar_movimento_na_transacao(
    conn, ator_id: int, produto_id: int, tipo: str, quantidade: int, origem_id: int,
    local_id: int | None = None, motivo: str | None = None, em=None,
) -> dict:
    """Lança um movimento e atualiza o saldo na transação do chamador.

    `quantidade` tem sinal (+ entra, - sai) e `origem_id` é o id do documento que o originou, na coluna
    que o `tipo` determina (compra, venda, cancelamento ou inventário). `em` é o momento do evento;
    sem ele vale `relogio.agora()`. Saída maior que o saldo lança RegraDeNegocio sem alterar nada:
    o chamador deixa a exceção subir e a transação inteira é desfeita.

    Ao movimentar vários produtos, use `registrar_movimentos_na_transacao`, que respeita a ordem de travas.
    """
    coluna, motivo = _validar_movimento(tipo, quantidade, origem_id, motivo)
    local_id = _local(conn, local_id)
    produto = repo_produtos.por_id(conn, produto_id)
    if produto is None:
        raise RegraDeNegocio("Produto não encontrado.")
    em = em or relogio.agora()

    if quantidade > 0:
        saldo_apos = repo.somar(conn, produto_id, local_id, quantidade, em)
    else:
        saldo_apos = repo.subtrair(conn, produto_id, local_id, -quantidade, em)
        if saldo_apos is None:
            disponivel = repo.saldo(conn, produto_id, local_id)
            raise RegraDeNegocio(
                f"Estoque insuficiente de {produto['nome']}: disponível {disponivel}, pedido {-quantidade}."
            )
    return repo.inserir_movimento(conn, {
        "produto_id": produto_id, "local_id": local_id, "tipo": tipo, "quantidade": quantidade,
        "saldo_apos": saldo_apos, coluna: origem_id, "motivo": motivo, "criado_por": ator_id, "criado_em": em,
    })


def registrar_movimentos_na_transacao(
    conn, ator_id: int, tipo: str, itens: list[tuple[int, int]], origem_id: int,
    local_id: int | None = None, motivo: str | None = None, em=None,
) -> list[dict]:
    """Vários produtos da mesma origem, em ordem crescente de `produto_id` (a ordem de travas do MER:
    duas operações concorrentes esperam uma pela outra em vez de entrar em deadlock).
    `itens` é uma lista de (produto_id, quantidade com sinal). Todos os movimentos compartilham o mesmo `em`."""
    em = em or relogio.agora()
    return [
        registrar_movimento_na_transacao(conn, ator_id, produto_id, tipo, quantidade, origem_id, local_id, motivo, em)
        for produto_id, quantidade in sorted(itens, key=lambda item: item[0])
    ]


# ---- consultas (gestor)

def saldos(ator_id: int, busca: str = "", incluir_inativos: bool = False, somente_abaixo_minimo: bool = False) -> list[dict]:
    """Posição atual de cada produto no local padrão: quantidade, mínimo e se está abaixo dele."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.ESTOQUE)
        return repo.listar_saldos(conn, local_padrao_id(conn), busca, incluir_inativos, somente_abaixo_minimo)


def historico(ator_id: int, produto_id: int | None = None, limite: int = 200) -> list[dict]:
    """Movimentos do mais recente ao mais antigo, de um produto ou de todos. Cada linha traz o
    saldo logo após o movimento, o responsável e a origem (`origem`, ex.: "Inventário #3")."""
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.ESTOQUE)
        linhas = repo.listar_movimentos(conn, produto_id, limite)
    for linha in linhas:
        linha["origem"] = next(
            (f"{rotulo} #{linha[coluna]}" for coluna, rotulo in ROTULO_ORIGEM.items() if linha.get(coluna) is not None),
            "",
        )
    return linhas


# ---- inventário

def _contagens_validas(contagens: dict[int, int]) -> dict[int, int]:
    if not contagens:
        raise RegraDeNegocio("Informe a contagem de pelo menos um produto.")
    validas = {}
    for produto_id, contada in contagens.items():
        validas[int(produto_id)] = validacao.inteiro_nao_negativo(contada, "a quantidade contada")
    return validas


def contar(ator_id: int, motivo: str, contagens: dict[int, int]) -> dict:
    """Inventário por contagem: para cada produto, ajusta o saldo do sistema para a quantidade contada.

    `contagens` é {produto_id: quantidade contada}. O ajuste é a diferença (contada - saldo do sistema),
    com motivo e responsável; produto sem diferença fica registrado na contagem mas não gera movimento.
    Devolve {"inventario": ..., "itens": [...], "ajustes": n}. Tudo ou nada.
    """
    motivo = validacao.texto_obrigatorio(motivo, "o motivo do inventário", 200)
    contagens = _contagens_validas(contagens)
    with db.transacao() as conn:
        permissoes.exigir(conn, ator_id, Funcao.ESTOQUE)
        local_id = local_padrao_id(conn)
        ausentes = set(contagens) - repo.produtos_existentes(conn, list(contagens))
        if ausentes:
            raise RegraDeNegocio("Há produto da contagem que não existe mais.")
        em = relogio.agora()
        # trava os saldos (em ordem de produto_id) antes de ler: a diferença é calculada sobre o saldo travado
        saldos_travados = repo.travar_saldos(conn, list(contagens), local_id)
        inventario = repo.criar_inventario(conn, local_id, motivo, ator_id, em)
        itens, ajustes = [], 0
        for produto_id in sorted(contagens):
            sistema, contada = saldos_travados[produto_id], contagens[produto_id]
            itens.append(repo.inserir_item_inventario(conn, inventario["id"], produto_id, sistema, contada))
            if contada != sistema:
                registrar_movimento_na_transacao(
                    conn, ator_id, produto_id, "ajuste_inventario", contada - sistema, inventario["id"],
                    local_id=local_id, motivo=motivo, em=em,
                )
                ajustes += 1
        return {"inventario": inventario, "itens": itens, "ajustes": ajustes}
