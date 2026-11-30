"""Severidade automática a partir da geometria da marcação (RDT1-59).

Sem modelo: o operador mede a marcação; a severidade é derivada pela geometria.
Regras da DNIT 060/2004-PRO, Anexo E. Nos limites ambíguos (50 mm de abertura,
10 mm de degrau, 15% de escamação) adota-se o **maior grau** (decisão do card).

Schema aceito por tipo (valores numéricos; `px` convertido por `icp_calibracao`):

* **2** — ``{"fissuras_area": int}``;
* **7** — ``{"abertura_mm"|"abertura_px", "degrau_mm"|"degrau_px", "tratada"}``;
* **14** — ``{"percentual_escamacao"}`` ou ``{"area_escamacao_px", "area_placa_px"}``;
* **3 / 12** — ``{"pedacos": int, "severidade_maioria": "B"|"M"|"A"}``.
"""
from __future__ import annotations

from typing import Any

from src.services.icp_calibracao import Calibracao, carregar_calibracao
from src.services.icp_catalogo import TIPOS_AUTO
from src.services.icp_severidade import (
    severidade_fissura_linear,
    severidade_placa_dividida,
    severidade_quebras_localizadas,
)

_LIMITE_ESCAMACAO_PCT = 15.0


def _numero(geometria: dict[str, Any], *chaves: str) -> float:
    for chave in chaves:
        if chave in geometria and geometria[chave] not in (None, ""):
            return float(geometria[chave])
    raise ValueError(f"geometria sem {chaves[0]!r}")


def _sem_negativo(valor: float, nome: str) -> float:
    valor = float(valor)
    if valor < 0:
        raise ValueError(f"{nome} não pode ser negativo")
    return valor


def severidade_fissura_de_canto(geometria: dict[str, Any]) -> str:
    fissuras = int(_sem_negativo(_numero(geometria, "fissuras_area", "fissuras"), "fissuras_area"))
    if fissuras == 0:
        return "B"
    return "M" if fissuras <= 2 else "A"


def severidade_fissura_linear_geo(
    geometria: dict[str, Any], calibracao: Calibracao | None = None
) -> str:
    calibracao = calibracao or carregar_calibracao()
    if "abertura_mm" in geometria:
        abertura = _sem_negativo(_numero(geometria, "abertura_mm"), "abertura_mm")
    else:
        abertura = calibracao.largura_mm(
            _sem_negativo(_numero(geometria, "abertura_px"), "abertura_px")
        )
    if "degrau_mm" in geometria:
        degrau = _sem_negativo(_numero(geometria, "degrau_mm"), "degrau_mm")
    elif "degrau_px" in geometria:
        degrau = calibracao.altura_mm(
            _sem_negativo(_numero(geometria, "degrau_px"), "degrau_px")
        )
    else:
        degrau = 0.0
    tratada = bool(geometria.get("tratada", False))
    return severidade_fissura_linear(abertura, degrau, tratada=tratada)


def severidade_rendilhado_escamacao(geometria: dict[str, Any]) -> str:
    if "percentual_escamacao" in geometria:
        percentual = _sem_negativo(
            _numero(geometria, "percentual_escamacao"), "percentual_escamacao"
        )
    else:
        area_escamacao = _sem_negativo(
            _numero(geometria, "area_escamacao_px"), "area_escamacao_px"
        )
        area_placa = _sem_negativo(_numero(geometria, "area_placa_px"), "area_placa_px")
        if area_placa <= 0:
            raise ValueError("area_placa_px deve ser maior que zero")
        percentual = area_escamacao / area_placa * 100.0
    if percentual > 100:
        raise ValueError("percentual de escamação não pode passar de 100%")
    if percentual == 0:
        return "B"
    return "A" if percentual >= _LIMITE_ESCAMACAO_PCT else "M"


def severidade_por_geometria(
    tipo: int,
    geometria: dict[str, Any] | None,
    calibracao: Calibracao | None = None,
) -> str:
    """Severidade B/M/A de um tipo do grupo automático a partir da geometria."""
    tipo = int(tipo)
    if tipo not in TIPOS_AUTO:
        raise ValueError(f"o defeito {tipo} não tem severidade automática")
    if not isinstance(geometria, dict) or not geometria:
        raise ValueError("informe a geometria da marcação")

    if tipo == 2:
        return severidade_fissura_de_canto(geometria)
    if tipo == 7:
        return severidade_fissura_linear_geo(geometria, calibracao)
    if tipo == 14:
        return severidade_rendilhado_escamacao(geometria)
    if tipo == 3:
        pedacos = int(_numero(geometria, "pedacos"))
        return severidade_placa_dividida(pedacos, str(geometria.get("severidade_maioria")))
    if tipo == 12:
        pedacos = int(_numero(geometria, "pedacos"))
        return severidade_quebras_localizadas(
            pedacos, str(geometria.get("severidade_maioria"))
        )
    raise ValueError(f"tipo sem regra de geometria: {tipo}")
