"""Relógio da loja, sempre em America/Recife.

O Streamlit Cloud roda em UTC: entre 21h e 24h em Recife, `date.today()` já seria o dia seguinte.
Os serviços usam `agora()` e `hoje()` daqui e gravam o momento do evento de forma explícita nos
INSERTs (o DEFAULT now() do banco fica só como rede de segurança).

`congelado()` fixa o relógio para testes e para o script de carga com datas passadas. É estado
global do processo: não use dentro do app web, onde várias sessões compartilham o processo.
"""
from contextlib import contextmanager
from datetime import date, datetime
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Recife")

_fixo: datetime | None = None


def agora() -> datetime:
    return _fixo if _fixo is not None else datetime.now(FUSO)


def hoje() -> date:
    return agora().date()


@contextmanager
def congelado(momento: datetime):
    """Faz `agora()` devolver `momento` (sem fuso é lido como horário de Recife) dentro do bloco."""
    global _fixo
    anterior = _fixo
    _fixo = momento.replace(tzinfo=FUSO) if momento.tzinfo is None else momento.astimezone(FUSO)
    try:
        yield
    finally:
        _fixo = anterior
