"""Carga de histórico para a análise da 2ª VA.

Chama os MESMOS serviços do app (compras, estoque, caixa, vendas, financeiro) com `relogio.congelado()`,
então regras, constraints, autoria e timestamps passados valem como numa operação real. Nada é gravado
por SQL direto. A simulação é cronológica, dia a dia: reposição, caixa, vendas, cancelamentos, baixas e
despesas. Os padrões (dia da semana, horário, tendência de alta, produtos campeões) são sintéticos.

Uso (a URL é obrigatória: o script nunca escolhe o banco sozinho):
    python scripts/popular.py --url postgresql://postgres:kaxa@localhost:5440/kaxa_carga
    python scripts/popular.py --secrets          # banco de .streamlit/secrets.toml (Supabase)

Só acrescenta dados. Roda uma vez por banco: se a carga já existe, aborta. Precisa das migrações aplicadas
e, de preferência, de um gestor e um operador ativos (sem gestor, cria contas de carga).
"""
import argparse
import math
import random
import sys
import tomllib
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from kaxa import db, relogio  # noqa: E402
from kaxa.erros import RegraDeNegocio  # noqa: E402
from kaxa.services import caixa, categorias, compras, estoque, financeiro, parceiros, produtos, usuarios, vendas  # noqa: E402

INICIO = date(2026, 9, 1)         # primeiro dia com vendas
FIM_VENDAS = date(2026, 11, 30)   # último dia com vendas e despesas
FIM_BAIXAS = date(2026, 12, 6)    # baixas de título seguem até aqui; nada fica no futuro
ABERTURA, FECHAMENTO = time(6, 55), time(22, 0)
FUNDO_INICIAL = Decimal("100")

# fornecedor: (prazo de pagamento em dias)
FORNECEDORES = {
    "Distribuidora Alvorada": 15,
    "Atacado Boa Safra": 30,
    "Laticinios Serra Verde": 7,
    "Higipack Distribuicao": 21,
}

# (categoria, fornecedor, nome, preço, custo, peso de venda)
CATALOGO = [
    ("Bebidas", "Distribuidora Alvorada", "Agua mineral 500ml", "2.50", "1.20", 10),
    ("Bebidas", "Distribuidora Alvorada", "Refrigerante cola lata 350ml", "5.00", "2.80", 14),
    ("Bebidas", "Distribuidora Alvorada", "Refrigerante guarana lata 350ml", "5.00", "2.70", 9),
    ("Bebidas", "Distribuidora Alvorada", "Suco de laranja 300ml", "6.50", "3.60", 6),
    ("Bebidas", "Distribuidora Alvorada", "Cerveja lata 350ml", "6.00", "3.50", 8),
    ("Bebidas", "Distribuidora Alvorada", "Energetico 250ml", "9.00", "5.50", 4),
    ("Bebidas", "Distribuidora Alvorada", "Isotonico 500ml", "7.50", "4.30", 3),
    ("Bebidas", "Distribuidora Alvorada", "Cha gelado 450ml", "6.00", "3.20", 3),
    ("Snacks", "Atacado Boa Safra", "Salgadinho de milho 80g", "7.00", "4.10", 7),
    ("Snacks", "Atacado Boa Safra", "Batata chips 90g", "8.50", "5.00", 6),
    ("Snacks", "Atacado Boa Safra", "Amendoim 150g", "5.50", "3.00", 4),
    ("Snacks", "Atacado Boa Safra", "Biscoito recheado 120g", "6.00", "3.30", 6),
    ("Snacks", "Atacado Boa Safra", "Biscoito agua e sal 170g", "4.50", "2.50", 3),
    ("Snacks", "Atacado Boa Safra", "Pipoca de micro-ondas", "5.00", "2.80", 2),
    ("Doces", "Atacado Boa Safra", "Chocolate ao leite 90g", "7.50", "4.50", 6),
    ("Doces", "Atacado Boa Safra", "Barra de cereal", "3.50", "1.90", 5),
    ("Doces", "Atacado Boa Safra", "Bala mastigavel", "2.00", "1.00", 6),
    ("Doces", "Atacado Boa Safra", "Chiclete", "2.50", "1.30", 5),
    ("Doces", "Atacado Boa Safra", "Bombom", "1.50", "0.80", 4),
    ("Doces", "Atacado Boa Safra", "Pirulito", "1.00", "0.45", 3),
    ("Mercearia", "Atacado Boa Safra", "Cafe torrado 250g", "14.00", "9.50", 2),
    ("Mercearia", "Atacado Boa Safra", "Acucar 1kg", "5.50", "3.60", 2),
    ("Mercearia", "Atacado Boa Safra", "Macarrao instantaneo", "4.50", "2.40", 5),
    ("Mercearia", "Atacado Boa Safra", "Pao de forma", "9.00", "5.50", 3),
    ("Frios e Laticinios", "Laticinios Serra Verde", "Leite integral 1L", "6.50", "4.30", 5),
    ("Frios e Laticinios", "Laticinios Serra Verde", "Iogurte 170g", "4.50", "2.60", 4),
    ("Frios e Laticinios", "Laticinios Serra Verde", "Queijo mussarela fatiado 150g", "12.00", "8.00", 2),
    ("Frios e Laticinios", "Laticinios Serra Verde", "Presunto fatiado 150g", "10.00", "6.50", 2),
    ("Higiene e Limpeza", "Higipack Distribuicao", "Papel higienico 4 rolos", "8.00", "4.80", 2),
    ("Higiene e Limpeza", "Higipack Distribuicao", "Sabonete", "3.50", "1.80", 2),
    ("Higiene e Limpeza", "Higipack Distribuicao", "Escova de dente", "9.00", "5.20", 1),
    ("Higiene e Limpeza", "Higipack Distribuicao", "Pilha AA 2 unidades", "9.50", "5.50", 2),
]

CLIENTES = [
    "Marcos Oliveira", "Patricia Lima", "Rafael Souza", "Camila Ferreira", "Bruno Almeida", "Juliana Costa",
    "Thiago Ribeiro", "Fernanda Martins", "Lucas Barbosa", "Aline Rocha", "Diego Carvalho", "Renata Gomes",
]

# despesas fixas: (dia do mês, categoria, descrição, valor médio, variação)
DESPESAS = [
    (5, "Aluguel", "Aluguel da loja", 700, 0),
    (5, "Pessoal", "Ajuda de custo do operador", 500, 0),
    (10, "Energia", "Conta de energia", 130, 25),
    (12, "Agua", "Conta de agua", 40, 6),
    (15, "Internet", "Internet e telefone", 90, 0),
]
CATEGORIAS_PAGAR = ["Aluguel", "Pessoal", "Energia", "Agua", "Internet"]
CATEGORIA_RECEBER = "Outras receitas"

FATOR_SEMANA = {0: 0.90, 1: 0.90, 2: 0.95, 3: 1.00, 4: 1.25, 5: 1.40, 6: 1.10}  # segunda=0
PESO_HORA = {7: 3, 8: 5, 9: 4, 10: 3, 11: 5, 12: 9, 13: 8, 14: 4, 15: 3, 16: 4, 17: 7, 18: 10, 19: 9, 20: 6, 21: 3}
VENDAS_POR_DIA = 2.65  # média antes dos fatores de dia da semana e de tendência
MEIOS = (("dinheiro", 30), ("pix", 40), ("cartao", 30))


def dt(dia: date, hora: time) -> datetime:
    return datetime.combine(dia, hora)


def escolher(rng: random.Random, pares):
    itens, pesos = zip(*pares)
    return rng.choices(itens, weights=pesos, k=1)[0]


class Carga:
    def __init__(self, semente: int):
        self.rng = random.Random(semente)
        self.eventos: dict[date, list] = {}  # agenda de baixas e compras a receber, por dia

    # ---------------------------------------------------------------- agenda
    def agendar(self, dia: date, hora: time, tarefa) -> None:
        self.eventos.setdefault(dia, []).append((hora, tarefa))

    # ---------------------------------------------------------------- atores
    def atores(self) -> None:
        linhas = db.consultar("SELECT id, perfil FROM usuario WHERE status = 'ativo' ORDER BY id")
        gestores = [l["id"] for l in linhas if l["perfil"] == "gestor"]
        operadores = [l["id"] for l in linhas if l["perfil"] == "operador"]
        if not gestores:
            email = "gestor.carga@kaxa.local"
            usuarios.resolver_acesso("carga-gestor", email, "Gestor da carga", [email])
            gestores = [db.consultar_um("SELECT id FROM usuario WHERE email = %s", (email,))["id"]]
            usuarios.pre_cadastrar(gestores[0], "operador.carga@kaxa.local", "Operador da carga", "operador")
            operadores = [db.consultar_um("SELECT id FROM usuario WHERE email = %s", ("operador.carga@kaxa.local",))["id"]]
            print("Sem gestor ativo: criei as contas gestor.carga@kaxa.local e operador.carga@kaxa.local.")
        if not operadores:
            print("Aviso: não há operador ativo. As vendas e o caixa ficam todos com o gestor.")
            operadores = gestores
        self.gestor, self.operador = gestores[0], operadores[0]

    # ---------------------------------------------------------------- cadastros
    def cadastros(self) -> None:
        if db.consultar_um("SELECT id FROM fornecedor WHERE nome = %s", ("Distribuidora Alvorada",)):
            raise SystemExit("A carga já foi aplicada neste banco (fornecedor 'Distribuidora Alvorada' existe). Nada feito.")
        g = self.gestor
        cats = {}
        for nome in dict.fromkeys(c[0] for c in CATALOGO):
            cats[nome] = categorias.criar(g, nome)["id"]
        self.fornecedores = {nome: parceiros.criar(g, "fornecedor", nome, telefone="8133330000")["id"] for nome in FORNECEDORES}
        self.clientes = [parceiros.criar(g, "cliente", nome)["id"] for nome in CLIENTES]
        self.produtos = {}
        for categoria, fornecedor, nome, preco, custo, peso in CATALOGO:
            minimo = max(4, round(peso * 1.2))
            p = produtos.criar(g, cats[categoria], None, nome, preco, minimo, custo)
            self.produtos[p["id"]] = {
                "id": p["id"], "nome": nome, "fornecedor": fornecedor, "preco": Decimal(preco),
                "custo": Decimal(custo), "peso": peso, "minimo": minimo, "alvo": minimo * 4,
            }
        self.saldo = {pid: 0 for pid in self.produtos}
        self.a_caminho = {pid: 0 for pid in self.produtos}
        existentes = {c["nome"] for c in financeiro.listar_categorias(g, incluir_inativas=True)}
        for nome in CATEGORIAS_PAGAR:
            if nome not in existentes:
                financeiro.criar_categoria(g, nome, "pagar")
        if CATEGORIA_RECEBER not in existentes:
            financeiro.criar_categoria(g, CATEGORIA_RECEBER, "receber")
        self.cat_fin = {(c["nome"], c["tipo"]): c["id"] for c in financeiro.listar_categorias(g, incluir_inativas=True)}

    # ---------------------------------------------------------------- compras
    def custo_do_dia(self, produto: dict, dia: date) -> Decimal:
        meses = (dia - INICIO).days / 30
        fator = Decimal(str(round(1 + 0.006 * meses + self.rng.uniform(-0.01, 0.01), 4)))
        return (produto["custo"] * fator).quantize(Decimal("0.01"))

    def comprar(self, dia: date, inicial: bool = False) -> None:
        """Abre um pedido por fornecedor com o que está baixo e agenda o recebimento."""
        for nome, prazo in FORNECEDORES.items():
            itens = []
            for p in self.produtos.values():
                if p["fornecedor"] != nome:
                    continue
                posicao = self.saldo[p["id"]] + self.a_caminho[p["id"]]
                if inicial:
                    qtd = round(p["alvo"] * 1.5)
                elif posicao <= p["minimo"] * 1.5:
                    qtd = p["alvo"] - posicao
                else:
                    continue
                if qtd > 0:
                    itens.append((p["id"], qtd, self.custo_do_dia(p, dia)))
            if not itens:
                continue
            atraso = 3 if inicial else self.rng.choice((1, 1, 1, 2))
            chegada = dia + timedelta(days=atraso)
            with relogio.congelado(dt(dia, time(9, self.rng.randint(0, 40)))):
                compra = compras.criar(self.gestor, self.fornecedores[nome], chegada + timedelta(days=prazo), None, itens)
            for pid, qtd, _ in itens:
                self.a_caminho[pid] += qtd
            cancela = not inicial and self.rng.random() < 0.04
            self.agendar(chegada, time(10, 30), lambda c=compra, i=itens, x=cancela: self.receber(c, i, x))

    def receber(self, compra: dict, itens, cancelar: bool) -> None:
        for pid, qtd, _ in itens:
            self.a_caminho[pid] -= qtd
        if cancelar:
            compras.cancelar(self.gestor, compra["id"])
            return
        recebida = compras.receber(self.gestor, compra["id"])
        for pid, qtd, _ in itens:
            self.saldo[pid] += qtd
        titulo = compras.obter(self.gestor, compra["id"])["titulo"]
        vencimento = recebida["vencimento"]
        if vencimento <= FIM_BAIXAS:
            self.agendar(vencimento, time(14, 0), lambda t=titulo["id"]: financeiro.quitar(self.gestor, t, "Pagamento ao fornecedor"))

    # ---------------------------------------------------------------- dia de loja
    def cesta(self) -> list[tuple[int, int]]:
        linhas = 1 + min(6, int(self.rng.expovariate(1 / 2.0)))
        cesta: dict[int, int] = {}
        for _ in range(linhas):
            pid = self.rng.choices(list(self.produtos), weights=[p["peso"] for p in self.produtos.values()], k=1)[0]
            qtd = self.rng.choices((1, 2, 3, 4), weights=(55, 25, 12, 8), k=1)[0]
            if self.saldo[pid] >= cesta.get(pid, 0) + qtd:
                cesta[pid] = cesta.get(pid, 0) + qtd
        return list(cesta.items())

    def venda(self, dia: date, hora: time, sessao_id: int, ator: int) -> None:
        cesta = self.cesta()
        if not cesta:
            return
        total = sum(self.produtos[pid]["preco"] * qtd for pid, qtd in cesta)
        meio = escolher(self.rng, MEIOS)
        recebido = referencia = None
        if meio == "dinheiro":
            nota = next(n for n in (5, 10, 20, 50, 100, 200) if n >= total or n == 200)
            recebido = max(total, Decimal(math.ceil(total / nota) * nota))
        else:
            referencia = f"{'PIX' if meio == 'pix' else 'NSU'} {self.rng.randint(100000, 999999)}"
        cliente = self.rng.choice(self.clientes) if self.rng.random() < 0.15 else None
        with relogio.congelado(dt(dia, hora)):
            try:
                venda = vendas.finalizar(ator, sessao_id, cesta, meio, vendas.nova_chave(), recebido, referencia, cliente)
            except RegraDeNegocio as erro:
                print(f"  venda ignorada em {dia} {hora}: {erro}")
                return
        for pid, qtd in cesta:
            self.saldo[pid] -= qtd
        self.vendas += 1
        if meio == "cartao" and (liquida := dia + timedelta(days=2)) <= FIM_BAIXAS:
            self.agendar(liquida, time(10, 0), lambda v=venda["id"], t=venda["titulo"]["id"]: self.liquidar_cartao(v, t))
        quando = datetime.combine(dia, hora) + timedelta(minutes=self.rng.randint(4, 12))
        if self.rng.random() < 0.02 and quando.time() <= time(21, 35):  # cancelamento pelo gestor, no mesmo turno
            self.agendar(dia, quando.time(), lambda v=venda, c=cesta, m=meio: self.cancelar(v, c, m))

    def liquidar_cartao(self, venda_id: int, titulo_id: int) -> None:
        if venda_id not in self.canceladas_ids:  # cancelada: o título já foi cancelado junto
            financeiro.quitar(self.gestor, titulo_id, "Liquidacao do cartao")

    def cancelar(self, venda: dict, cesta, meio: str) -> None:
        motivo = self.rng.choice(("Cliente desistiu", "Item errado no carrinho", "Cobranca em duplicidade"))
        vendas.cancelar(self.gestor, venda["id"], motivo, reembolso_confirmado=meio != "cartao")
        for pid, qtd in cesta:
            self.saldo[pid] += qtd
        self.canceladas += 1
        self.canceladas_ids.add(venda["id"])

    def dia_de_loja(self, dia: date) -> None:
        ator = self.gestor if dia.weekday() == 6 else self.operador
        with relogio.congelado(dt(dia, ABERTURA)):
            sessao = caixa.abrir(ator, FUNDO_INICIAL)
        tendencia = 1 + 0.35 * (dia - INICIO).days / (FIM_VENDAS - INICIO).days
        pico_mes = 1.15 if dia.day <= 5 else 1.0
        media = VENDAS_POR_DIA * FATOR_SEMANA[dia.weekday()] * tendencia * pico_mes
        n = max(0, round(self.rng.gauss(media, media * 0.25)))
        pesos = {h: w * (1.4 if h >= 18 and dia.weekday() in (4, 5) else 1) for h, w in PESO_HORA.items()}
        for _ in range(n):
            hora = self.rng.choices(list(pesos), weights=list(pesos.values()), k=1)[0]
            minuto = self.rng.randint(0, 59)
            self.agendar(dia, time(hora, minuto, self.rng.randint(0, 59)), lambda h=time(hora, minuto): self.venda(dia, h, sessao["id"], ator))
        self.executar(dia)
        with relogio.congelado(dt(dia, time(21, 40))):
            esperado = caixa.resumo(ator, sessao["id"])["esperado"]
            sobra = int((esperado - FUNDO_INICIAL) // 10) * 10
            if sobra > 0:
                caixa.sangria(ator, sessao["id"], sobra, "Recolhimento para o cofre")
        with relogio.congelado(dt(dia, FECHAMENTO)):
            esperado = caixa.resumo(ator, sessao["id"])["esperado"]
            diferenca = Decimal(self.rng.choices((0, -1, -2, 1, -5), weights=(85, 5, 4, 4, 2), k=1)[0])
            caixa.fechar(ator, sessao["id"], max(Decimal(0), esperado + diferenca))

    def executar(self, dia: date) -> None:
        """Roda a agenda do dia em ordem de horário. Tarefas podem agendar outras no mesmo dia."""
        while self.eventos.get(dia):
            self.eventos[dia].sort(key=lambda e: e[0])
            hora, tarefa = self.eventos[dia].pop(0)
            with relogio.congelado(dt(dia, hora)):
                tarefa()

    # ---------------------------------------------------------------- financeiro avulso
    def despesas_do_dia(self, dia: date) -> None:
        g = self.gestor
        for dia_mes, categoria, descricao, valor, variacao in DESPESAS:
            if dia.day == dia_mes:
                v = Decimal(str(round(valor + self.rng.uniform(-variacao, variacao), 2)))
                with relogio.congelado(dt(dia, time(9, 0))):
                    financeiro.lancar_avulso(g, "pagar", self.cat_fin[(categoria, "pagar")], descricao, v, dia, ja_liquidado=True)
        if dia.day == 20:
            with relogio.congelado(dt(dia, time(9, 30))):
                valor = Decimal(str(round(self.rng.uniform(60, 95), 2)))
                financeiro.lancar_avulso(g, "receber", self.cat_fin[(CATEGORIA_RECEBER, "receber")], "Comissao de recarga de celular", valor, dia, ja_liquidado=True)

    def inventario_do_mes(self, dia: date) -> None:
        """Último dia do mês: contagem com pequenas perdas em alguns itens."""
        if (dia + timedelta(days=1)).month == dia.month:
            return
        elegiveis = [pid for pid, s in self.saldo.items() if s > 2]
        sorteados = self.rng.sample(elegiveis, min(4, len(elegiveis)))
        contagem = {pid: self.saldo[pid] - self.rng.choice((1, 1, 2)) for pid in sorteados}
        with relogio.congelado(dt(dia, time(22, 30))):
            estoque.contar(self.gestor, "Inventario mensal", contagem)
        self.saldo.update(contagem)

    # ---------------------------------------------------------------- execução
    def rodar(self) -> None:
        self.vendas = self.canceladas = 0
        self.canceladas_ids: set[int] = set()
        self.atores()
        if caixa.sessao_atual(self.gestor) is not None:
            raise SystemExit("Há um caixa aberto neste banco. Feche-o antes da carga. Nada feito.")
        self.cadastros()
        base = INICIO - timedelta(days=4)
        print(f"Pedido inicial em {base} e histórico de {INICIO} a {FIM_BAIXAS}...")
        self.comprar(base, inicial=True)
        dia = base
        while dia <= FIM_BAIXAS:
            if INICIO <= dia <= FIM_VENDAS:
                if dia.weekday() in (0, 3) and dia <= FIM_VENDAS - timedelta(days=6):  # última semana sem repor: sobra o que está baixo
                    self.comprar(dia)
                self.despesas_do_dia(dia)
                self.dia_de_loja(dia)  # roda a agenda do dia com o caixa aberto
                self.inventario_do_mes(dia)
            else:
                self.executar(dia)
            if dia.day == 1 or dia == FIM_VENDAS:
                print(f"  {dia}: {self.vendas} vendas, {self.canceladas} canceladas")
            dia += timedelta(days=1)
        print(f"Pronto: {self.vendas} vendas ({self.canceladas} canceladas).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    origem = ap.add_mutually_exclusive_group(required=True)
    origem.add_argument("--url", help="URL PostgreSQL do banco que recebe a carga")
    origem.add_argument("--secrets", action="store_true", help="usa [database] url de .streamlit/secrets.toml")
    ap.add_argument("--semente", type=int, default=2026, help="semente do sorteio (mesma semente, mesmo histórico)")
    args = ap.parse_args()
    if args.secrets:
        with open(RAIZ / ".streamlit" / "secrets.toml", "rb") as f:
            url = tomllib.load(f)["database"]["url"]
    else:
        url = args.url
    destino = urlsplit(url)
    print(f"Destino: {destino.hostname}:{destino.port}{destino.path}")
    db._url = lambda: url
    Carga(args.semente).rodar()


if __name__ == "__main__":
    main()
