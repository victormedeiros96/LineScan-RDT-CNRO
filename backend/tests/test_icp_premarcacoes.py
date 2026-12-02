"""Pré-marcações automáticas do ICP (RDT1-66).

Valida o mapeamento aprovado na RDT1-64 (remendo→T8/T9, panela→T20 registro,
otherwise descartado), a conciliação com manuais e a idempotência.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.services import icp_premarcacoes

_INVENTARIO = {
    "placas": [
        {"id": "P0001", "roi": {"largura": 1000, "altura": 2000}},
        {"id": "P0002", "roi": {"largura": 1000, "altura": 2000}},
        {"id": "P0003", "roi": {"largura": 1000, "altura": 2000}},
        {"id": "P0004", "roi": {"largura": 1000, "altura": 2000}},
    ]
}


def _det(placa_id, classe, area_m2, conf=0.8, box=None):
    return {
        "placa_id": placa_id,
        "amostra_id": "A001",
        "km": 0.1,
        "classe": classe,
        "det_conf": 0.9,
        "cls_conf": conf,
        "box": box or [0.0, 0.0, 500.0, 1000.0],
        "area_m2": area_m2,
    }


def _patologias(deteccoes):
    return {
        "modelo": {"nome": "patologia_v1", "versao": "1.0.0"},
        "deteccoes": deteccoes,
    }


def test_mapeamento_e_dedupe(tmp_path: Path) -> None:
    patologias = _patologias(
        [
            # duplicata na mesma placa/tipo: mantém a de maior confiança
            _det("P0001", "remendo", 0.5, conf=0.6),
            _det("P0001", "remendo", 0.5, conf=0.9),
            _det("P0002", "remendo", 0.1, conf=0.7),
            _det("P0003", "panela", 0.2),
            _det("P0004", "otherwise", 0.0),
        ]
    )
    payload = icp_premarcacoes.gerar_premarcacoes(
        tmp_path, patologias=patologias, inventario=_INVENTARIO, manuais=[]
    )

    premarcacoes = payload["premarcacoes"]
    assert len(premarcacoes) == 2
    por_placa = {p["placa_id"]: p for p in premarcacoes}
    assert por_placa["P0001"]["tipo"] == 8  # 0,5 m² > 0,45
    assert por_placa["P0001"]["confianca"]["classificador"] == 0.9
    assert por_placa["P0001"]["origem"] == "auto"
    assert por_placa["P0001"]["severidade"] == "B"
    assert por_placa["P0001"]["severidade_pendente"] is True
    assert por_placa["P0001"]["box"] == {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}
    assert por_placa["P0002"]["tipo"] == 9  # 0,1 m² <= 0,45

    registros = payload["registros"]
    assert len(registros) == 1
    assert registros[0]["tipo"] == 20
    assert registros[0]["dedutivel"] is False
    assert registros[0]["placa_id"] == "P0003"

    assert payload["resumo"] == {
        "premarcacoes": 2,
        "registros": 1,
        "descartadas": 1,
        "ignoradas_por_manual": 0,
    }
    assert (tmp_path / icp_premarcacoes.ARQUIVO).is_file()


def test_limite_area_045() -> None:
    assert icp_premarcacoes._tipo_remendo(0.45) == 9
    assert icp_premarcacoes._tipo_remendo(0.4501) == 8


def test_manual_vence_e_nao_duplica(tmp_path: Path) -> None:
    patologias = _patologias(
        [
            _det("P0001", "remendo", 0.5),
            _det("P0002", "remendo", 0.1),
        ]
    )
    manuais = [{"placa_id": "P0001", "tipo": 8, "ativo": True}]
    payload = icp_premarcacoes.gerar_premarcacoes(
        tmp_path, patologias=patologias, inventario=_INVENTARIO, manuais=manuais
    )

    assert payload["resumo"]["ignoradas_por_manual"] == 1
    assert [p["placa_id"] for p in payload["premarcacoes"]] == ["P0002"]


def test_reexecucao_idempotente(tmp_path: Path) -> None:
    patologias = _patologias([_det("P0001", "remendo", 0.5), _det("P0003", "panela", 0.2)])
    primeiro = icp_premarcacoes.gerar_premarcacoes(
        tmp_path, patologias=patologias, inventario=_INVENTARIO, manuais=[]
    )
    segundo = icp_premarcacoes.gerar_premarcacoes(
        tmp_path, patologias=patologias, inventario=_INVENTARIO, manuais=[]
    )

    assert primeiro["premarcacoes"] == segundo["premarcacoes"]
    assert primeiro["registros"] == segundo["registros"]
    assert icp_premarcacoes.carregar_premarcacoes(tmp_path)["premarcacoes"] == primeiro["premarcacoes"]


def test_carregar_sem_arquivo_retorna_none(tmp_path: Path) -> None:
    assert icp_premarcacoes.carregar_premarcacoes(tmp_path) is None


def test_json_persistido_e_valido(tmp_path: Path) -> None:
    patologias = _patologias([_det("P0001", "remendo", 0.5)])
    payload = icp_premarcacoes.gerar_premarcacoes(
        tmp_path, patologias=patologias, inventario=_INVENTARIO, manuais=[]
    )
    conteudo = json.loads((tmp_path / icp_premarcacoes.ARQUIVO).read_text(encoding="utf-8"))
    assert conteudo == payload
