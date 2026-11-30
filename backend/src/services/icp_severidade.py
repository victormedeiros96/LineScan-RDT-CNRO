"""Severidade de defeitos do ICP — DNIT 060/2004-PRO, Anexo E (RDT1-56).

Implementa as matrizes de **placa dividida (3)** e **quebras localizadas (12)**,
que combinam o nº de pedaços com a *severidade da maioria das fissuras*, e a
severidade de **fissura linear (7)**, cuja abertura (e degrau) define B/M/A.

Leitura adotada para 3 e 12 (documentada no card #56): a "severidade da maioria
das fissuras" é a severidade de fissura do item 7. A DNIT 061/2004-TER define o
tipo do defeito, mas não graus de severidade; o item 7 da 060 é a única
definição de severidade de fissura na norma. Por isso 3 e 12 ficam no grupo
**auto com validação** (o resultado deve ser conferido na rotulagem).
"""
from __future__ import annotations

_SEVERIDADES = ("B", "M", "A")
_ORDEM = {"B": 1, "M": 2, "A": 3}

# Linhas: severidade da maioria das fissuras (B/M/A).
# Colunas: nº de pedaços.
_MATRIZ_PLACA_DIVIDIDA: dict[str, tuple[str, str, str]] = {
    "B": ("B", "B", "M"),
    "M": ("M", "M", "A"),
    "A": ("M", "A", "A"),
}
_MATRIZ_QUEBRAS_LOCALIZADAS: dict[str, tuple[str, str, str]] = {
    "B": ("B", "B", "M"),
    "M": ("B", "M", "A"),
    "A": ("M", "A", "A"),
}


def _severidade(sev: str) -> str:
    valor = str(sev).strip().upper()
    if valor not in _SEVERIDADES:
        raise ValueError(f"severidade inválida: {sev!r}. Use B, M ou A.")
    return valor


def severidade_fissura_linear(
    abertura_mm: float,
    degrau_mm: float = 0.0,
    *,
    tratada: bool = False,
) -> str:
    """Severidade de fissura linear (item 7): abertura (mm) e degrau (mm)."""
    abertura = float(abertura_mm)
    degrau = float(degrau_mm)
    if abertura < 0 or degrau < 0:
        raise ValueError("abertura e degrau não podem ser negativos")

    if degrau >= 10:
        return "A"
    if tratada:
        # Tratada em boas condições e sem degrau = B; com degrau (<10) = M.
        return "M" if degrau > 0 else "B"
    if abertura >= 50:
        return "A"
    if abertura >= 12 or degrau > 0:
        return "M"
    return "B"


def severidade_placa_dividida(pedacos: int, severidade_maioria: str) -> str:
    """Severidade do defeito 3 (placa dividida)."""
    pedacos = int(pedacos)
    if pedacos < 4:
        raise ValueError("placa dividida exige 4 ou mais pedaços")
    coluna = 0 if pedacos <= 5 else 1 if pedacos <= 8 else 2
    return _MATRIZ_PLACA_DIVIDIDA[_severidade(severidade_maioria)][coluna]


def severidade_quebras_localizadas(pedacos: int, severidade_maioria: str) -> str:
    """Severidade do defeito 12 (quebras localizadas / punchout)."""
    pedacos = int(pedacos)
    if pedacos < 2:
        raise ValueError("quebras localizadas exigem 2 ou mais pedaços")
    coluna = 0 if pedacos <= 3 else 1 if pedacos <= 5 else 2
    return _MATRIZ_QUEBRAS_LOCALIZADAS[_severidade(severidade_maioria)][coluna]


def maior_severidade(severidades: list[str]) -> str:
    """Maior grau entre as fissuras (para resumir a 'maioria' por placa)."""
    if not severidades:
        raise ValueError("informe ao menos uma severidade")
    return max((_severidade(s) for s in severidades), key=_ORDEM.__getitem__)
