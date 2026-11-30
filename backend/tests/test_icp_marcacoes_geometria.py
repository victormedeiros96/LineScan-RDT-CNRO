"""Integração marcação + geometria → severidade → ICP (RDT1-59).

Exercita o caminho de serviço (sem HTTP) de ``icp_marcacoes.adicionar``: quando
o tipo é automático e a severidade não vem no rótulo, ela é calculada pela
geometria e a amostra é recalculada. Complementa ``test_icp_marcacoes.py``
(API) e ``test_icp_severidade_geometria.py`` (unidade).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.services import icp_marcacoes, resultado_store

TOTAL_PLACAS = 20.0


@pytest.fixture()
def viagem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "BR-364"
    base.mkdir()
    estado: dict[str, list[dict]] = {"resultados": []}

    def _carregar(viagem_nome: str, tipo_analise: str | None = None, session=None):
        return [dict(item) for item in estado["resultados"]]

    def _persistir(**kwargs) -> int:
        for novo in kwargs["resultados"]:
            estado["resultados"] = [
                item
                for item in estado["resultados"]
                if item.get("amostra") != novo.get("amostra")
            ]
            estado["resultados"].append(dict(novo))
        return len(kwargs["resultados"])

    monkeypatch.setattr(resultado_store, "carregar_resultados", _carregar)
    monkeypatch.setattr(resultado_store, "persistir_resultados", _persistir)
    return base


@pytest.mark.parametrize(
    "tipo, geometria, severidade",
    [
        (2, {"fissuras_area": 3}, "A"),
        (7, {"abertura_mm": 50}, "A"),
        (14, {"percentual_escamacao": 20}, "A"),
        (3, {"pedacos": 9, "severidade_maioria": "B"}, "M"),
        (12, {"pedacos": 6, "severidade_maioria": "M"}, "A"),
    ],
)
def test_geometria_gera_severidade_e_recalcula_icp(
    viagem: Path, tipo: int, geometria: dict, severidade: str
) -> None:
    marcacao, resultado = icp_marcacoes.adicionar(
        viagem,
        "BR-364",
        placa_id="P001",
        amostra="A1",
        total_placas=TOTAL_PLACAS,
        tipo=tipo,
        geometria=geometria,
    )

    assert marcacao["tipo"] == tipo
    assert marcacao["severidade"] == severidade
    assert marcacao["geometria"] == geometria
    # A amostra foi recalculada com o defeito marcado.
    assert resultado["total_placas"] == TOTAL_PLACAS
    assert resultado["vdc"] > 0
    assert 0 <= resultado["icp"] < 100
    assert resultado["composicao"]["marcacoes_manuais"] == 1


def test_atualizar_geometria_muda_a_severidade(viagem: Path) -> None:
    marcacao, _ = icp_marcacoes.adicionar(
        viagem,
        "BR-364",
        placa_id="P002",
        amostra="A1",
        total_placas=TOTAL_PLACAS,
        tipo=7,
        geometria={"abertura_mm": 12},
    )
    assert marcacao["severidade"] == "M"

    atualizada, resultado = icp_marcacoes.atualizar(
        viagem,
        "BR-364",
        marcacao["id"],
        total_placas=TOTAL_PLACAS,
        geometria={"abertura_mm": 50},
    )
    assert atualizada["severidade"] == "A"
    assert resultado["vdc"] > 0


def test_tipo_auto_sem_geometria_falha(viagem: Path) -> None:
    with pytest.raises(ValueError):
        icp_marcacoes.adicionar(
            viagem,
            "BR-364",
            placa_id="P003",
            amostra="A1",
            total_placas=TOTAL_PLACAS,
            tipo=2,
        )


def test_geometria_invalida_falha(viagem: Path) -> None:
    with pytest.raises(ValueError):
        icp_marcacoes.adicionar(
            viagem,
            "BR-364",
            placa_id="P004",
            amostra="A1",
            total_placas=TOTAL_PLACAS,
            tipo=14,
            geometria={"percentual_escamacao": 120},
        )
