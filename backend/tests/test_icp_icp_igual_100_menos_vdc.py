"""ICP = 100 - VDC no recálculo e na leitura (card RDT1-76).

Regressão: após adicionar marcações, ``icp``/``vdc``/``vdt`` eram recalculados,
mas a coluna persistida ``valor`` ficava congelada no valor anterior; na leitura
``icp`` vinha desse ``valor`` obsoleto, então a tela mostrava um ICP diferente de
``100 - VDC``. Estes testes cobrem o caminho de escrita (``_recalcular``) e o de
leitura (``resultado_store._item``) — sem depender de FastAPI/banco.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.services import icp_marcacoes, resultado_store


def test_recalculo_grava_valor_igual_ao_icp() -> None:
    """O recálculo por marcação deve regravar ``valor`` = ICP (100 - VDC)."""
    resultado = {
        "amostra": "A001",
        "km": 0,
        "total_placas": 3,
        "valor": 91.70,  # valor obsoleto (bug): precisa ser sobrescrito
        "vdc": 0.0,
        "defeitos": [],
        "defeitos_ficha": [],
    }
    marcacoes = [
        {
            "tipo": 2,
            "severidade": "A",
            "placa_id": "P0001",
            "amostra": "A001",
            "ativo": True,
        }
    ]

    novo = icp_marcacoes._recalcular(resultado, marcacoes, total_placas=3)

    assert novo["icp"] == pytest.approx(100.0 - novo["vdc"], abs=1e-9)
    assert novo["valor"] == pytest.approx(novo["icp"])
    assert novo["valor"] != pytest.approx(91.70)


def test_recalculo_sem_defeitos_grava_valor_100() -> None:
    """Sem defeitos o ICP é 100; ``valor`` também precisa acompanhar."""
    resultado = {
        "amostra": "A001",
        "km": 0,
        "total_placas": 3,
        "valor": 91.70,
        "defeitos": [],
        "defeitos_ficha": [],
    }

    novo = icp_marcacoes._recalcular(resultado, [], total_placas=3)

    assert novo["icp"] == pytest.approx(100.0)
    assert novo["valor"] == pytest.approx(100.0)


def test_item_deriva_icp_de_vdc_apesar_de_valor_obsoleto() -> None:
    """A leitura garante ICP = 100 - VDC mesmo com ``valor`` obsoleto no banco."""
    registro = SimpleNamespace(
        km=214,
        amostra="A001",
        tipo_analise="icp",
        valor=91.70,  # valor obsoleto gravado antes do recálculo
        norma="DNIT 062/2004-PRO",
        conceito="Excelente",
        n_estacoes=None,
        calculado_em=None,
        detalhe={"vdc": 42.94, "vdt": 42.92, "q": 1},
    )

    item = resultado_store._item(registro)

    assert item["vdc"] == pytest.approx(42.94)
    assert item["icp"] == pytest.approx(57.06)
    assert item["valor"] == pytest.approx(57.06)
    assert item["icp"] == pytest.approx(100.0 - item["vdc"], abs=0.01)


def test_item_sem_vdc_mantem_valor_persistido() -> None:
    """Registro antigo sem ``vdc`` no detalhe usa o ``valor`` gravado."""
    registro = SimpleNamespace(
        km=5,
        amostra=None,
        tipo_analise="icp",
        valor=3.14,
        norma="DNIT 062/2004-PRO",
        conceito="Bom",
        n_estacoes=None,
        calculado_em=None,
        detalhe={},
    )

    item = resultado_store._item(registro)

    assert item["valor"] == pytest.approx(3.14)
    assert item["icp"] == pytest.approx(3.14)
