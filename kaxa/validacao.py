"""Normalização e validação de entradas, reutilizável por todos os serviços.

Cada função devolve o valor limpo ou lança RegraDeNegocio com mensagem para o usuário.
"""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from kaxa.erros import RegraDeNegocio

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def texto_obrigatorio(valor, campo: str, maximo: int = 120) -> str:
    texto = " ".join(str(valor or "").split())
    if not texto:
        raise RegraDeNegocio(f"Informe {campo}.")
    if len(texto) > maximo:
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} deve ter no máximo {maximo} caracteres.")
    return texto


def texto_opcional(valor, campo: str, maximo: int = 120) -> str | None:
    texto = " ".join(str(valor or "").split())
    if not texto:
        return None
    return texto_obrigatorio(texto, campo, maximo)


def sku(valor) -> str:
    codigo = str(valor or "").strip().upper()
    if not codigo or re.search(r"\s", codigo):
        raise RegraDeNegocio("Informe o SKU, sem espaços.")
    if len(codigo) > 40:
        raise RegraDeNegocio("O SKU deve ter no máximo 40 caracteres.")
    return codigo


def codigo_barras(valor) -> str | None:
    """Opcional. Vazio vira None, para que vários produtos possam ficar sem código."""
    codigo = str(valor or "").strip()
    if not codigo:
        return None
    if re.search(r"\s", codigo) or len(codigo) > 40:
        raise RegraDeNegocio("Código de barras inválido: sem espaços e até 40 caracteres.")
    return codigo


def dinheiro(valor, campo: str = "o preço") -> Decimal:
    """Valor monetário positivo com 2 casas, vindo de Decimal, int ou texto (não de float)."""
    if isinstance(valor, float):
        valor = str(valor)
    try:
        numero = Decimal(str(valor).replace(",", ".")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise RegraDeNegocio(f"Informe {campo} em reais.") from None
    if numero <= 0:
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} deve ser maior que zero.")
    if numero >= Decimal("10000000000"):
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} é grande demais.")
    return numero


def inteiro_nao_negativo(valor, campo: str) -> int:
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        raise RegraDeNegocio(f"Informe {campo} como número inteiro.") from None
    if numero < 0 or numero > 1_000_000:
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} deve estar entre 0 e 1.000.000.")
    return numero


def documento(valor) -> str | None:
    """CPF (11) ou CNPJ (14 dígitos). Aceita pontuação; guarda só os dígitos."""
    digitos = re.sub(r"\D", "", str(valor or ""))
    if not digitos:
        return None
    if len(digitos) not in (11, 14):
        raise RegraDeNegocio("Documento deve ter 11 dígitos (CPF) ou 14 (CNPJ).")
    return digitos


def email(valor) -> str | None:
    texto = str(valor or "").strip().lower()
    if not texto:
        return None
    if not _EMAIL.match(texto) or len(texto) > 160:
        raise RegraDeNegocio("E-mail inválido.")
    return texto


def termo_busca(valor) -> str:
    """Escapa curingas do ILIKE para a busca tratar o texto digitado literalmente."""
    texto = str(valor or "").strip()
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
