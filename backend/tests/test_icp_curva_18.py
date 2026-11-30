"""Regressão da curva 6.18 (placa bailarina) — RDT1-57.

Decisão: enquanto a fonte CERL/Manual não estiver disponível, mantém-se a curva
da planilha da concessionária (a imagem 6.18 do PDF da DNIT 062 é duplicata da
6.4). Este teste trava os valores hoje usados, para qualquer troca ser explícita.
"""

from __future__ import annotations

import pytest

from src.services.icp_calculator import valor_deduzivel

# Valores da curva da planilha (VD em %, por severidade), conferidos no cálculo.
ESPERADO = {
    "B": {10: 3.484, 25: 9.866, 50: 30.0},
    "M": {10: 8.579, 25: 19.757, 50: 35.187},
    "A": {10: 16.243, 25: 34.72, 50: 55.216},
}


@pytest.mark.parametrize("severidade", ["B", "M", "A"])
def test_curva_18_bate_snapshot(severidade: str) -> None:
    for densidade, vd in ESPERADO[severidade].items():
        assert valor_deduzivel(18, severidade, densidade) == pytest.approx(
            vd, abs=0.01
        )


def test_curva_18_cresce_com_a_densidade() -> None:
    for severidade in ("B", "M", "A"):
        valores = [valor_deduzivel(18, severidade, d) for d in (0, 10, 25, 50, 100)]
        assert valores == sorted(valores)


def test_curva_18_ordenada_por_severidade() -> None:
    for densidade in (10, 25, 50):
        assert (
            valor_deduzivel(18, "B", densidade)
            <= valor_deduzivel(18, "M", densidade)
            <= valor_deduzivel(18, "A", densidade)
        )
