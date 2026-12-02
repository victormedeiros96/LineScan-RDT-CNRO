"""API de revisão das pré-marcações do ICP (RDT1-67).

Fluxo: listar → editar → confirmar (recalcula) → descartar, com persistência
JSON (sem banco real, `resultado_store` mockado).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core.config import Settings
from src.core.dependencies import get_settings_dep
from src.main import app
from src.services import resultado_store

_PLANILHA = {
    "amostras": [{"id": "A001", "placas": ["P0001", "P0002"]}],
    "placas": [
        {"id": "P0001", "amostra_id": "A001"},
        {"id": "P0002", "amostra_id": "A001"},
    ],
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    viagem = tmp_path / "BR-364"
    viagem.mkdir()
    (viagem / "icp_placas.json").write_text(json.dumps(_PLANILHA), encoding="utf-8")
    (viagem / "icp_premarcacoes.json").write_text(
        json.dumps(
            {
                "norma": "DNIT 060/2004-PRO",
                "premarcacoes": [
                    {
                        "id": "P0001-T8",
                        "placa_id": "P0001",
                        "amostra_id": "A001",
                        "km": 0.1,
                        "tipo": 8,
                        "severidade": "B",
                        "dedutivel": True,
                        "status": "pendente",
                        "revisao_pendente": True,
                        "box": {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5},
                        "confianca": {"detector": 0.9, "classificador": 0.8},
                    }
                ],
                "registros": [
                    {
                        "id": "P0003-T20-0",
                        "placa_id": "P0003",
                        "amostra_id": "A002",
                        "tipo": 20,
                        "severidade": None,
                        "dedutivel": False,
                        "status": "pendente",
                        "revisao_pendente": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(dados_dir=tmp_path)
    app.dependency_overrides[get_settings_dep] = lambda: settings

    estado: dict[str, list[dict]] = {"resultados": []}

    def _carregar(viagem_nome, tipo_analise=None, session=None):
        return [dict(item) for item in estado["resultados"]]

    def _persistir(**kwargs):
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
    try:
        yield TestClient(app), viagem
    finally:
        app.dependency_overrides.clear()


def test_listar_premarcacoes(client) -> None:
    http, _ = client
    resposta = http.get("/api/relatorios/icp/BR-364/premarcacoes")
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert len(corpo["premarcacoes"]) == 1
    assert len(corpo["registros"]) == 1


def test_editar_confirmar_e_recalcular(client) -> None:
    http, viagem = client

    resposta = http.patch(
        "/api/relatorios/icp/BR-364/premarcacoes/P0001-T8",
        json={"tipo": 9, "severidade": "M"},
    )
    assert resposta.status_code == 200
    assert resposta.json()["premarcacao"]["tipo"] == 9

    resposta = http.post(
        "/api/relatorios/icp/BR-364/premarcacoes/P0001-T8/confirmar",
        json={"autor": "fiscal"},
    )
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["premarcacao"]["status"] == "confirmada"
    assert corpo["resultado"] is not None

    marcacoes = http.get("/api/relatorios/icp/BR-364/marcacoes").json()["marcacoes"]
    assert len(marcacoes) == 1
    assert marcacoes[0]["tipo"] == 9
    assert marcacoes[0]["severidade"] == "M"


def test_descartar_registro(client) -> None:
    http, _ = client
    resposta = http.post(
        "/api/relatorios/icp/BR-364/premarcacoes/P0003-T20-0/descartar"
    )
    assert resposta.status_code == 200
    assert resposta.json()["premarcacao"]["status"] == "descartada"
