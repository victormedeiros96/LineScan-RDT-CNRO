"""Carregamento do pipeline patologia_v1 via ModelManager (RDT1-63).

Verifica lazy load, reuso/refcount e descarga por TTL usando o gerenciador real
com um carregador injetado (sem Ultralytics).
"""

from __future__ import annotations

import time
from pathlib import Path

from src.services.model_lifecycle import ModelManager
from src.services.model_loader import listar_modelos
from src.services.patologia_v1 import PatologiaPipeline

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELOS_DIR = BACKEND_DIR.parent / "modelos"
ICP_DIR = MODELOS_DIR / "icp"


class _FakeModel:
    def __init__(self, path):
        self.path = str(path)


def _config_patologia():
    icp = next(m for m in listar_modelos(MODELOS_DIR) if m.tipo == "icp")
    assert icp.config.patologia is not None
    return icp.config.patologia


def test_carregar_adquire_modelos_e_close_libera() -> None:
    manager = ModelManager(start_reaper=False)
    carregados: list[str] = []

    def loader(path):
        carregados.append(str(path))
        return _FakeModel(path)

    pipe = PatologiaPipeline.carregar(
        ICP_DIR, _config_patologia(), manager=manager, loader=loader
    )

    assert len(carregados) == 2
    assert len(manager.snapshot()) == 2
    assert isinstance(pipe.det, _FakeModel)
    assert isinstance(pipe.cls, _FakeModel)

    pipe.close()
    # descarregado só após o TTL de ociosidade
    assert len(manager.snapshot()) == 2
    liberados = manager.reap_idle(now=time.monotonic() + manager.ttl + 1)
    assert len(liberados) == 2
    assert manager.snapshot() == []


def test_carregar_reutiliza_modelo_ja_carregado() -> None:
    manager = ModelManager(start_reaper=False)
    chamadas: list[str] = []

    def loader(path):
        chamadas.append(str(path))
        return _FakeModel(path)

    pipe1 = PatologiaPipeline.carregar(
        ICP_DIR, _config_patologia(), manager=manager, loader=loader
    )
    pipe1.close()
    pipe2 = PatologiaPipeline.carregar(
        ICP_DIR, _config_patologia(), manager=manager, loader=loader
    )
    pipe2.close()

    # cada arquivo é carregado uma única vez (reuso entre aquisições)
    assert len(chamadas) == 2
    assert len(set(chamadas)) == 2
