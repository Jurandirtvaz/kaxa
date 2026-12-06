"""Normalização e validação de entradas, reutilizável por todos os serviços.

Cada função devolve o valor limpo ou lança RegraDeNegocio com mensagem para o usuário.
"""
import re
import unicodedata
from datetime import date, datetime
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


def sem_acento(texto: str) -> str:
    """Tira os acentos ("Água" vira "Agua"). Maiúsculas e minúsculas ficam como estão."""
    decomposto = unicodedata.normalize("NFD", texto)
    return unicodedata.normalize("NFC", "".join(c for c in decomposto if not unicodedata.combining(c)))


def nome(valor, campo: str, maximo: int = 120) -> str:
    """Nome de cadastro: gravado sem acento, para a busca e a unicidade não dependerem dele."""
    return sem_acento(texto_obrigatorio(valor, campo, maximo))


def texto_opcional(valor, campo: str, maximo: int = 120) -> str | None:
    texto = " ".join(str(valor or "").split())
    if not texto:
        return None
    return texto_obrigatorio(texto, campo, maximo)


def codigo_barras(valor) -> str | None:
    """Opcional. Vazio vira None, para que vários produtos possam ficar sem código."""
    codigo = str(valor or "").strip()
    if not codigo:
        return None
    if re.search(r"\s", codigo) or len(codigo) > 40:
        raise RegraDeNegocio("Código de barras inválido: sem espaços e até 40 caracteres.")
    return codigo


def dinheiro(valor, campo: str = "o preço", permitir_zero: bool = False) -> Decimal:
    """Valor monetário com 2 casas, vindo de Decimal, int ou texto (não de float). Positivo, ou zero se permitido."""
    if isinstance(valor, float):
        valor = str(valor)
    try:
        numero = Decimal(str(valor).replace(",", ".")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise RegraDeNegocio(f"Informe {campo} em reais.") from None
    if numero < 0 or (numero == 0 and not permitir_zero):
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} deve ser maior que zero.")
    if numero >= Decimal("10000000000"):
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} é grande demais.")
    return numero


def custo(valor) -> Decimal | None:
    """Custo (preço de compra) é opcional: vazio vira None. Informado, aceita zero (brinde, bonificação)."""
    if valor is None or not str(valor).strip():
        return None
    return dinheiro(valor, "o custo", permitir_zero=True)


def inteiro_nao_negativo(valor, campo: str) -> int:
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        raise RegraDeNegocio(f"Informe {campo} como número inteiro.") from None
    if numero < 0 or numero > 1_000_000:
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} deve estar entre 0 e 1.000.000.")
    return numero


def inteiro_positivo(valor, campo: str) -> int:
    numero = inteiro_nao_negativo(valor, campo)
    if numero == 0:
        raise RegraDeNegocio(f"{campo[0].upper()}{campo[1:]} deve ser maior que zero.")
    return numero


def data(valor, campo: str) -> date:
    """Aceita date ou texto AAAA-MM-DD."""
    if isinstance(valor, datetime):
        valor = valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return date.fromisoformat(str(valor).strip())
    except ValueError:
        raise RegraDeNegocio(f"Informe {campo} como data válida.") from None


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
    """Tira acentos (os nomes são gravados sem) e escapa curingas do ILIKE para a busca ser literal."""
    texto = sem_acento(str(valor or "").strip())
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
