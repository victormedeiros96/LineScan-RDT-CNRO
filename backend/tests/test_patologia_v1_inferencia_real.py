"""Smoke test de inferência real do pipeline patologia_v1 (RDT1-63).

Requer Ultralytics (instalado na imagem do backend); sem ele, o teste é pulado.
Usa a imagem de exemplo vendorizada em ``tests/fixtures/patologia_v1``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("ultralytics")

from src.services.model_lifecycle import ModelManager  # noqa: E402
from src.services.model_loader import listar_modelos  # noqa: E402
from src.services.patologia_v1 import carregar_pipeline  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELOS_DIR = BACKEND_DIR.parent / "modelos"
ICP_DIR = MODELOS_DIR / "icp"
EXEMPLO = BACKEND_DIR / "tests" / "fixtures" / "patologia_v1" / "exemplo.png"


def test_inferencia_real_na_imagem_de_exemplo() -> None:
    icp = next(m for m in listar_modelos(MODELOS_DIR) if m.tipo == "icp")
    assert icp.config.patologia is not None

    manager = ModelManager(start_reaper=False)
    pipe = carregar_pipeline(ICP_DIR, icp.config.patologia, manager=manager, device="cpu")
    try:
        dets = pipe.predict_path(EXEMPLO)
    finally:
        pipe.close()

    assert len(dets) >= 1, "a imagem de exemplo deve produzir ao menos uma detecção"
    for det in dets:
        assert det.label in {"panela", "remendo", "otherwise"}
        assert 0.0 <= det.det_conf <= 1.0
        assert 0.0 <= det.cls_conf <= 1.0
        x1, y1, x2, y2 = det.box
        assert x2 > x1 and y2 > y1
