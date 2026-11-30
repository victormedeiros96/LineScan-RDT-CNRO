"""Testes da severidade por geometria (RDT1-59)."""

from __future__ import annotations

import pytest

from src.services.icp_calibracao import Calibracao
from src.services.icp_severidade_geometria import (
    severidade_fissura_de_canto,
    severidade_por_geometria,
    severidade_rendilhado_escamacao,
)

CALIB = Calibracao(mm_por_px_x=1.0, mm_por_px_y=1.0, origem="teste")


@pytest.mark.parametrize(
    "fissuras, esperado", [(0, "B"), (1, "M"), (2, "M"), (3, "A")]
)
def test_fissura_de_canto(fissuras: int, esperado: str) -> None:
    assert severidade_fissura_de_canto({"fissuras_area": fissuras}) == esperado


def test_fissura_linear_mm_e_limites_conservadores() -> None:
    assert severidade_por_geometria(7, {"abertura_mm": 11}, CALIB) == "B"
    assert severidade_por_geometria(7, {"abertura_mm": 12}, CALIB) == "M"
    assert severidade_por_geometria(7, {"abertura_mm": 49.9}, CALIB) == "M"
    assert severidade_por_geometria(7, {"abertura_mm": 50}, CALIB) == "A"
    assert severidade_por_geometria(7, {"abertura_mm": 5, "degrau_mm": 10}, CALIB) == "A"
    assert severidade_por_geometria(7, {"abertura_mm": 60, "tratada": True}, CALIB) == "B"


def test_fissura_linear_px_usa_calibracao() -> None:
    assert severidade_por_geometria(7, {"abertura_px": 50}, CALIB) == "A"
    calib = Calibracao(mm_por_px_x=0.5, mm_por_px_y=0.5, origem="teste")
    assert severidade_por_geometria(7, {"abertura_px": 20}, calib) == "B"


@pytest.mark.parametrize(
    "percentual, esperado", [(0, "B"), (1, "M"), (14.9, "M"), (15, "A"), (50, "A")]
)
def test_rendilhado_por_percentual(percentual: float, esperado: str) -> None:
    assert (
        severidade_rendilhado_escamacao({"percentual_escamacao": percentual})
        == esperado
    )


def test_rendilhado_por_areas() -> None:
    assert (
        severidade_rendilhado_escamacao(
            {"area_escamacao_px": 20, "area_placa_px": 100}
        )
        == "A"
    )
    assert (
        severidade_rendilhado_escamacao(
            {"area_escamacao_px": 10, "area_placa_px": 100}
        )
        == "M"
    )


def test_placa_dividida_e_quebras() -> None:
    assert severidade_por_geometria(3, {"pedacos": 6, "severidade_maioria": "B"}) == "B"
    assert severidade_por_geometria(3, {"pedacos": 9, "severidade_maioria": "B"}) == "M"
    assert severidade_por_geometria(12, {"pedacos": 6, "severidade_maioria": "M"}) == "A"


def test_geometria_invalida_falha() -> None:
    with pytest.raises(ValueError, match="automática"):
        severidade_por_geometria(1, {"x": 1})
    with pytest.raises(ValueError, match="geometria"):
        severidade_por_geometria(2, {})
    with pytest.raises(ValueError):
        severidade_por_geometria(2, {"fissuras_area": -1})
    with pytest.raises(ValueError):
        severidade_por_geometria(14, {"percentual_escamacao": 120})
    with pytest.raises(ValueError):
        severidade_por_geometria(14, {"area_escamacao_px": 1, "area_placa_px": 0})
