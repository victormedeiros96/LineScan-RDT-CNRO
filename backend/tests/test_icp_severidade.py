"""Testes da severidade de 3/12 e fissura linear (RDT1-56)."""

from __future__ import annotations

import pytest

from src.services.icp_severidade import (
    maior_severidade,
    severidade_fissura_linear,
    severidade_placa_dividida,
    severidade_quebras_localizadas,
)


@pytest.mark.parametrize(
    "pedacos, maioria, esperado",
    [
        (4, "B", "B"),
        (5, "B", "B"),
        (6, "B", "B"),
        (8, "B", "B"),
        (9, "B", "M"),
        (4, "M", "M"),
        (7, "M", "M"),
        (9, "M", "A"),
        (4, "A", "M"),
        (6, "A", "A"),
        (9, "A", "A"),
    ],
)
def test_placa_dividida(pedacos: int, maioria: str, esperado: str) -> None:
    assert severidade_placa_dividida(pedacos, maioria) == esperado


@pytest.mark.parametrize(
    "pedacos, maioria, esperado",
    [
        (2, "B", "B"),
        (3, "B", "B"),
        (4, "B", "B"),
        (5, "B", "B"),
        (6, "B", "M"),
        (2, "M", "B"),
        (4, "M", "M"),
        (6, "M", "A"),
        (2, "A", "M"),
        (5, "A", "A"),
        (6, "A", "A"),
    ],
)
def test_quebras_localizadas(pedacos: int, maioria: str, esperado: str) -> None:
    assert severidade_quebras_localizadas(pedacos, maioria) == esperado


@pytest.mark.parametrize(
    "abertura, degrau, tratada, esperado",
    [
        (5, 0, False, "B"),
        (11.9, 0, False, "B"),
        (12, 0, False, "M"),
        (50, 0, False, "A"),
        (50.1, 0, False, "A"),
        (30, 0, True, "B"),
        (60, 0, True, "B"),
        (30, 5, True, "M"),
        (60, 11, True, "A"),
        (5, 11, False, "A"),
        (5, 10, False, "A"),
        (5, 4, False, "M"),
    ],
)
def test_fissura_linear(
    abertura: float, degrau: float, tratada: bool, esperado: str
) -> None:
    assert (
        severidade_fissura_linear(abertura, degrau, tratada=tratada) == esperado
    )


def test_limites_invalidos() -> None:
    with pytest.raises(ValueError):
        severidade_placa_dividida(3, "B")
    with pytest.raises(ValueError):
        severidade_quebras_localizadas(1, "B")
    with pytest.raises(ValueError):
        severidade_placa_dividida(4, "X")
    with pytest.raises(ValueError):
        severidade_fissura_linear(-1)
    with pytest.raises(ValueError):
        severidade_fissura_linear(10, -1)


def test_maior_severidade() -> None:
    assert maior_severidade(["B", "A", "M"]) == "A"
    assert maior_severidade(["B", "B", "B"]) == "B"
    with pytest.raises(ValueError):
        maior_severidade([])
