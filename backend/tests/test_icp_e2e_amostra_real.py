"""Teste ponta a ponta rotulagem -> ICP com uma amostra real (RDT1-58).

Entrada: ficha real da concessionária (``Anexo II.10``, aba ``ICP_2``, 20
placas), com as patologias rotuladas por placa no catálogo do ICP
(``T<tipo>[-<severidade>]``). Passos: resolve cada rótulo pelo catálogo, valida
a combinação, agrega as contagens por classe e calcula o ICP da amostra.
Resultado: comparado com o ICP calculado na ficha de referência.

A ficha registra as contagens por defeito/severidade; a fixture distribui essas
contagens em ``P001..P020`` para exercitar o caminho de rotulagem por placa. A
soma por classe reproduz exatamente a ficha. Fonte: DNIT 062/2004-PRO.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from src.services.icp_calculator import calcular_icp_amostra
from src.services.icp_catalogo import resolver_defeito, validar_combinacao

FIXTURE = Path(__file__).parent / "fixtures" / "icp_e2e_amostra_real.json"
TOLERANCIA_ICP = 1.0


@pytest.fixture(scope="module")
def amostra() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_rotulagem_resolve_e_valida_todas_as_classes(amostra: dict[str, Any]) -> None:
    classes: set[str] = set()
    for _placa, classe in amostra["rotulagem"]:
        tipo, severidade = resolver_defeito(classe=classe)
        esperada = None if severidade in (None, "", "U") else severidade
        assert validar_combinacao(tipo, severidade) == (tipo, esperada)
        classes.add(classe)
    assert classes == {"T8-B", "T10", "T15"}


def test_rotulagem_cobre_as_20_placas(amostra: dict[str, Any]) -> None:
    placas = {placa for placa, _ in amostra["rotulagem"]}
    assert len(placas) == amostra["total_placas"]


def test_icp_ponta_a_ponta_reproduz_a_ficha(amostra: dict[str, Any]) -> None:
    total = float(amostra["total_placas"])
    contagem: Counter[tuple[int, str]] = Counter()
    for _placa, classe in amostra["rotulagem"]:
        tipo, severidade = resolver_defeito(classe=classe)
        # Revalida: nenhuma classe sem curva entra no cálculo.
        validar_combinacao(tipo, severidade)
        chave = (tipo, "U" if severidade in (None, "", "U") else severidade)
        contagem[chave] += 1

    entradas = [
        {"tipo": tipo, "severidade": severidade, "placas_afetadas": placas}
        for (tipo, severidade), placas in contagem.items()
    ]
    resultado = calcular_icp_amostra(entradas, total)
    referencia = amostra["referencia"]

    assert abs(resultado["icp"] - referencia["icp"]) <= TOLERANCIA_ICP
    assert resultado["conceito"] == referencia["conceito"]
    # Além da tolerância de ±1, o método reproduz exatamente a ficha.
    assert resultado["vdt"] == pytest.approx(referencia["vdt"])
    assert resultado["vdc"] == pytest.approx(referencia["vdc"])
    assert resultado["icp"] == pytest.approx(referencia["icp"])
