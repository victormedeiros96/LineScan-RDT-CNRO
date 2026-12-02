"""E2E do fluxo de autorotulagem assistida do ICP (RDT1-68).

Cobre, sem GPU (pipeline falso): detecção por placa → pré-marcações → revisão
(editar/confirmar/descartar) → recálculo do ICP, e garante que o caminho
automático confirmado produz o **mesmo ICP** que a marcação manual equivalente.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.core.config import Settings
from src.core.dependencies import get_settings_dep
from src.main import app
from src.services import (
    icp_patologia,
    icp_premarcacoes,
    resultado_store,
)
from src.services.patologia_v1 import Detection

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELOS_DIR = BACKEND_DIR.parent / "modelos"


class _FakePipeline:
    """Devolve as mesmas detecções para qualquer ROI (remendo + panela)."""

    def predict(self, image):
        return [
            Detection(box=(0.0, 0.0, 512.0, 1024.0), det_conf=0.9, label="remendo", cls_conf=0.85),
            Detection(box=(0.0, 0.0, 64.0, 64.0), det_conf=0.7, label="panela", cls_conf=0.6),
        ]


_ROI = {"largura": 1024, "altura": 2048}
_INVENTARIO = {
    "amostras": [{"id": "A001", "placas": ["P0001", "P0002"], "n_placas": 2}],
    "placas": [
        {"id": "P0001", "amostra_id": "A001", "km": 0.1, "roi": {"arquivo": "icp_placa0001.png", **_ROI}},
        {"id": "P0002", "amostra_id": "A001", "km": 0.2, "roi": {"arquivo": "icp_placa0002.png", **_ROI}},
    ],
}


def _preparar_viagem(base: Path, com_deteccoes: bool) -> dict:
    base.mkdir(parents=True, exist_ok=True)
    (base / "icp_placas.json").write_text(json.dumps(_INVENTARIO), encoding="utf-8")
    rois = base / "icp_rois"
    rois.mkdir(exist_ok=True)
    for nome in ("icp_placa0001.png", "icp_placa0002.png"):
        cv2.imwrite(str(rois / nome), np.zeros((32, 16, 3), dtype=np.uint8))
    if not com_deteccoes:
        return {}
    patologias = icp_patologia.detectar_patologias_placas(
        base, _INVENTARIO, MODELOS_DIR, pipeline=_FakePipeline()
    )
    icp_premarcacoes.gerar_premarcacoes(
        base, patologias=patologias, inventario=_INVENTARIO, manuais=[]
    )
    return patologias


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = Settings(dados_dir=tmp_path)
    app.dependency_overrides[get_settings_dep] = lambda: settings

    estado: dict[str, list[dict]] = {}

    def _carregar(viagem_nome, tipo_analise=None, session=None):
        return [dict(item) for item in estado.get(viagem_nome, [])]

    def _persistir(**kwargs):
        viagem = kwargs["viagem_nome"]
        atual = estado.setdefault(viagem, [])
        for novo in kwargs["resultados"]:
            atual[:] = [i for i in atual if i.get("amostra") != novo.get("amostra")]
            atual.append(dict(novo))
        return len(kwargs["resultados"])

    monkeypatch.setattr(resultado_store, "carregar_resultados", _carregar)
    monkeypatch.setattr(resultado_store, "persistir_resultados", _persistir)
    try:
        yield TestClient(app), tmp_path
    finally:
        app.dependency_overrides.clear()


def test_fluxo_completo_e_regressao_manual(client) -> None:
    http, tmp = client

    # 1) viagem com autorotulagem: detecção → pré-marcações
    _preparar_viagem(tmp / "AUTO", com_deteccoes=True)

    listagem = http.get("/api/relatorios/icp/AUTO/premarcacoes").json()
    pendentes = [p for p in listagem["premarcacoes"] if p["status"] == "pendente"]
    registros = [r for r in listagem["registros"] if r["status"] == "pendente"]
    assert len(pendentes) == 2  # uma por placa
    assert len(registros) == 2  # panela (T20) por placa

    # 2) revisão: descarta os registros T20 e ajusta+confirma o reparo da P0001
    for registro in registros:
        assert http.post(
            f"/api/relatorios/icp/AUTO/premarcacoes/{registro['id']}/descartar"
        ).status_code == 200

    resp = http.patch(
        "/api/relatorios/icp/AUTO/premarcacoes/P0001-T8",
        json={"severidade": "A"},
    )
    assert resp.status_code == 200

    resp = http.post(
        "/api/relatorios/icp/AUTO/premarcacoes/P0001-T8/confirmar",
        json={"autor": "fiscal"},
    )
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["premarcacao"]["status"] == "confirmada"
    icp_auto = corpo["resultado"]["icp"]

    # apenas P0001 remendo foi confirmado; P0002 segue pendente (não calcula)
    marcacoes = http.get("/api/relatorios/icp/AUTO/marcacoes").json()["marcacoes"]
    assert len(marcacoes) == 1
    assert marcacoes[0]["placa_id"] == "P0001"
    assert (marcacoes[0]["tipo"], marcacoes[0]["severidade"]) == (8, "A")

    # 3) regressão: mesma marcação, feita manualmente, num viagem limpa
    _preparar_viagem(tmp / "MANUAL", com_deteccoes=False)
    resp = http.post(
        "/api/relatorios/icp/MANUAL/marcacoes",
        json={"placa_id": "P0001", "tipo": 8, "severidade": "A"},
    )
    assert resp.status_code == 200, resp.text
    icp_manual = resp.json()["resultado"]["icp"]

    assert icp_auto == icp_manual


def test_descartadas_nao_entram_no_calculo(client) -> None:
    http, tmp = client
    _preparar_viagem(tmp / "AUTO", com_deteccoes=True)

    # descarta tudo
    listagem = http.get("/api/relatorios/icp/AUTO/premarcacoes").json()
    for item in listagem["premarcacoes"] + listagem["registros"]:
        http.post(
            f"/api/relatorios/icp/AUTO/premarcacoes/{item['id']}/descartar"
        )

    marcacoes = http.get("/api/relatorios/icp/AUTO/marcacoes").json()["marcacoes"]
    assert marcacoes == []
