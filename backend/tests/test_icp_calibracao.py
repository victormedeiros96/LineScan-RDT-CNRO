"""Testes da calibração pixel→mm do ICP (RDT1-53)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.services.icp_calibracao import (
    Calibracao,
    aplicar_nos_metadados,
    calibrar_por_dimensao,
    calibrar_por_frame,
    carregar_calibracao,
)


def test_frame_padrao_4096x1024_4x2m() -> None:
    calibracao = calibrar_por_frame()
    assert calibracao.mm_por_px_x == pytest.approx(4000.0 / 4096.0)
    assert calibracao.mm_por_px_y == pytest.approx(2000.0 / 1024.0)
    assert calibracao.origem == "frame"


def test_por_dimensao_conhecida() -> None:
    assert calibrar_por_dimensao(4096, 4000) == pytest.approx(0.9765625)
    with pytest.raises(ValueError):
        calibrar_por_dimensao(0, 4000)


def test_conversoes_e_area() -> None:
    calibracao = Calibracao(1.0, 2.0, "teste")
    assert calibracao.largura_mm(10) == 10.0
    assert calibracao.altura_mm(10) == 20.0
    assert calibracao.area_mm2(10, 10) == 200.0


def test_carrega_bloco_do_config(tmp_path: Path) -> None:
    caminho = tmp_path / "config.json"
    caminho.write_text(
        json.dumps(
            {
                "calibracao": {
                    "largura_frame_px": 2048,
                    "altura_frame_px": 1024,
                    "largura_frame_m": 4,
                    "altura_frame_m": 2,
                }
            }
        ),
        encoding="utf-8",
    )
    calibracao = carregar_calibracao(caminho)
    assert calibracao.mm_por_px_x == pytest.approx(4000.0 / 2048.0)


def test_override_por_viagem() -> None:
    calibracao = carregar_calibracao(
        override={"mm_por_px_x": 2.0, "mm_por_px_y": 2.0, "origem": "por_placa"}
    )
    assert calibracao.mm_por_px_x == 2.0
    assert calibracao.origem == "por_placa"
    with pytest.raises(ValueError):
        carregar_calibracao(override={"mm_por_px_x": -1})


def test_aplicar_nos_metadados_nao_muta_original() -> None:
    meta = {"rodovia": "BR-364"}
    atualizado = aplicar_nos_metadados(meta, Calibracao(1.0, 2.0, "teste"))
    assert meta == {"rodovia": "BR-364"}
    assert atualizado["calibracao"] == {
        "mm_por_px_x": 1.0,
        "mm_por_px_y": 2.0,
        "origem": "teste",
    }
