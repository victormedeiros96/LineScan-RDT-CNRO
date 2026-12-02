"""Detecção de patologias por placa do ICP (RDT1-65).

Usa um pipeline falso (sem Ultralytics) para validar associação por placa,
área em m², resumo e persistência de ``icp_patologias.json``.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from src.services import icp_patologia
from src.services.patologia_v1 import Detection

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELOS_DIR = BACKEND_DIR.parent / "modelos"


class _FakePipeline:
    def __init__(self, dets):
        self._dets = dets
        self.closed = False

    def predict(self, image):
        return list(self._dets)

    def close(self):
        self.closed = True


def _escrever_png(caminho: Path) -> None:
    cv2.imwrite(str(caminho), np.zeros((10, 10, 3), dtype=np.uint8))


def _inventario(tmp_path: Path) -> dict:
    rois = tmp_path / "icp_rois"
    rois.mkdir()
    _escrever_png(rois / "icp_placa0001.png")
    _escrever_png(rois / "icp_placa0002.png")
    return {
        "placas": [
            {
                "id": "P0001", "amostra_id": "A001", "km": 0.00256,
                "roi": {"arquivo": "icp_placa0001.png"},
            },
            {
                "id": "P0002", "amostra_id": "A001", "km": 0.00768,
                "roi": {"arquivo": "icp_placa0002.png"},
            },
            {
                "id": "P0003", "amostra_id": "A002", "km": 0.0128,
                "roi": None,
            },
        ]
    }


def test_detectar_patologias_associa_por_placa_e_persiste(tmp_path: Path) -> None:
    inventario = _inventario(tmp_path)
    det = Detection(box=(0.0, 0.0, 512.0, 1024.0), det_conf=0.9, label="remendo", cls_conf=0.8)
    pipe = _FakePipeline([det])

    payload = icp_patologia.detectar_patologias_placas(
        tmp_path, inventario, MODELOS_DIR, pipeline=pipe
    )

    assert payload["modelo"]["nome"] == "patologia_v1"
    assert payload["modelo"]["versao"] == "1.0.0"
    assert payload["resumo"] == {
        "total_placas": 3,
        "placas_com_deteccao": 2,
        "total_deteccoes": 2,
        "por_classe": {"remendo": 2},
    }

    deteccoes = payload["deteccoes"]
    assert {d["placa_id"] for d in deteccoes} == {"P0001", "P0002"}
    for d in deteccoes:
        assert d["amostra_id"] == "A001"
        assert d["classe"] == "remendo"
        # 512x1024 px / 1024² px/m² = 0,5 m²
        assert d["area_m2"] == 0.5

    arquivo = tmp_path / icp_patologia.ARQUIVO
    assert arquivo.is_file()
    assert json.loads(arquivo.read_text(encoding="utf-8")) == payload
    # pipeline injetado não é fechado pelo serviço
    assert pipe.closed is False


def test_carregar_patologias_sem_arquivo_retorna_none(tmp_path: Path) -> None:
    assert icp_patologia.carregar_patologias(tmp_path) is None
