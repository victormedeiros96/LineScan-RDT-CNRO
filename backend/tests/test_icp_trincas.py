"""Trincas do ICP com o trinca-detector (RDT1-74)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.services import icp_trincas
from src.services.icp_calibracao import Calibracao


def _mascara_barra(altura: int = 50, largura: int = 60, x0: int = 25, espessura: int = 10) -> np.ndarray:
    mascara = np.zeros((altura, largura), dtype=bool)
    mascara[:, x0 : x0 + espessura] = True
    return mascara


def test_medir_abertura_pela_largura_da_mascara() -> None:
    mascara = _mascara_barra(espessura=10)
    pontos = np.array([[30, 5], [30, 45]], dtype=float)

    abertura = icp_trincas.medir_abertura_mm(
        mascara, pontos, mm_por_px_x=1.0, mm_por_px_y=1.0
    )

    assert abertura is not None
    assert 9.0 <= abertura <= 12.0


def test_medir_abertura_usa_calibracao_anisotropica() -> None:
    # Barra horizontal (trinca transversal): a espessura é medida em y.
    mascara = np.zeros((80, 40), dtype=bool)
    mascara[30:40, :] = True
    pontos = np.array([[5, 35], [35, 35]], dtype=float)

    abertura = icp_trincas.medir_abertura_mm(
        mascara, pontos, mm_por_px_x=1.0, mm_por_px_y=2.0
    )

    assert abertura is not None
    assert abertura >= 18.0


def test_medir_abertura_sem_mascara_retorna_none() -> None:
    assert (
        icp_trincas.medir_abertura_mm(
            np.zeros((10, 10), dtype=bool),
            np.array([[1, 1], [5, 5]], dtype=float),
            mm_por_px_x=1.0,
            mm_por_px_y=1.0,
        )
        is None
    )


def test_extrair_trincas_mapeia_km_e_calcula_severidade() -> None:
    calibracao = Calibracao(mm_por_px_x=1.0, mm_por_px_y=1.0, origem="teste")
    mascara = _mascara_barra(espessura=20)  # ~20 mm -> M
    prob = np.zeros((3, mascara.shape[0], mascara.shape[1]), dtype=float)
    prob[1] = np.where(mascara, 1.0, 0.0)
    formas = [
        {
            "label": "trinca",
            "confidence": "0.9",
            "points": [30.0, 5.0, 30.0, 45.0],
        },
        {"label": "junta", "confidence": "1.0", "points": [0.0, 0.0, 60.0, 0.0]},
    ]

    trincas = icp_trincas.extrair_trincas(
        formas,
        prob,
        escala=1.0,
        y0_global=100.0,
        km0=1.0,
        bloco_indice=2,
        calibracao=calibracao,
    )

    assert len(trincas) == 1
    trinca = trincas[0]
    assert trinca["bloco_indice"] == 2
    assert trinca["severidade"] == "M"
    assert trinca["km"] == round(1.0 + 125.0 * icp_trincas._MM_POR_PX_DISPLAY / 1e6, 6)
    assert trinca["x_m_inicio"] == round(30 * icp_trincas._MM_POR_PX_DISPLAY / 1000, 3)


def test_inferir_formas_usa_handler_e_nao_perde_mascara() -> None:
    class _Handler:
        def probabilidade(self, imagem):
            prob = np.zeros((3, imagem.shape[0], imagem.shape[1]), dtype=float)
            prob[1, :, 10:20] = 1.0
            prob[2, :, 10:20] = 1.0
            return prob

        def polilinhas(self, mascara, escala_mm):
            if mascara.any():
                return [np.array([[0, 0], [0, 10]], dtype=np.float32)]
            return []

    class _Modelo:
        _handler = _Handler()

        def detectar(self, imagem):  # pragma: no cover - não deve ser usado
            raise AssertionError("detectar não deveria ser chamado")

    formas, prob = icp_trincas.inferir_formas_com_probabilidade(
        _Modelo(), np.zeros((40, 40), dtype=np.uint8), 0.8
    )

    assert prob is not None
    assert {forma["label"] for forma in formas} == {"trinca", "junta"}


def test_inferir_formas_cai_para_detectar_sem_handler() -> None:
    class _Modelo:
        def detectar(self, imagem):
            return [{"label": "trinca", "points": [0, 0, 1, 1]}]

    formas, prob = icp_trincas.inferir_formas_com_probabilidade(
        _Modelo(), np.zeros((10, 10), dtype=np.uint8), 0.8
    )

    assert prob is None
    assert formas[0]["label"] == "trinca"


def _inventario() -> dict:
    return {
        "placas": [
            {
                "id": "P0001",
                "amostra_id": "A001",
                "km": 1.0005,
                "km_inicio": 1.0,
                "km_fim": 1.001,
                "poligono": [[0, 0], [100, 0], [100, 200], [0, 200]],
                "poligono_m": [
                    {"x_m": 0.0, "km": 1.0},
                    {"x_m": 4.0, "km": 1.0},
                    {"x_m": 4.0, "km": 1.001},
                    {"x_m": 0.0, "km": 1.001},
                ],
            }
        ]
    }


def _trinca(pontos, pontos_m, abertura, severidade="M") -> dict:
    kms = [p["km"] for p in pontos_m]
    xs = [p["x_m"] for p in pontos_m]
    return {
        "pontos": pontos,
        "pontos_m": pontos_m,
        "km": sum(kms) / len(kms),
        "km_inicio": min(kms),
        "km_fim": max(kms),
        "x_m_inicio": min(xs),
        "x_m_fim": max(xs),
        "abertura_mm": abertura,
        "severidade": severidade,
        "confianca": 0.9,
    }


def test_associar_placas_agrega_por_placa_e_normaliza_box() -> None:
    pontos_m = [{"x_m": 1.0, "km": 1.0002}, {"x_m": 1.0, "km": 1.0008}]
    trinca = _trinca(
        pontos=[[25.0, 40.0], [25.0, 160.0]], pontos_m=pontos_m, abertura=14.0
    )

    premarcacoes = icp_trincas.associar_placas([trinca], _inventario())

    assert len(premarcacoes) == 1
    item = premarcacoes[0]
    assert item["id"] == "P0001-T7"
    assert item["tipo"] == 7
    assert item["severidade"] == "M"
    assert item["dedutivel"] is True
    assert item["geometria"] == {"abertura_mm": 14.0}
    assert len(item["formas"]) == 1
    box = item["formas"][0]
    assert 0.0 <= box["x"] <= 1.0
    assert 0.0 <= box["y"] <= 1.0


def test_associar_placas_fora_do_trecho_e_ignorada() -> None:
    pontos_m = [{"x_m": 99.0, "km": 9.0}]
    trinca = _trinca(pontos=[[10.0, 10.0]], pontos_m=pontos_m, abertura=10.0)

    assert icp_trincas.associar_placas([trinca], _inventario()) == []


def test_gerar_trincas_persiste_payload(tmp_path: Path) -> None:
    pontos_m = [{"x_m": 1.0, "km": 1.0002}, {"x_m": 1.0, "km": 1.0008}]
    trinca = _trinca(
        pontos=[[25.0, 40.0], [25.0, 160.0]], pontos_m=pontos_m, abertura=14.0
    )

    payload = icp_trincas.gerar_trincas(
        tmp_path, trincas=[trinca], inventario=_inventario()
    )

    assert payload["resumo"]["total_trincas"] == 1
    assert payload["resumo"]["placas_com_trinca"] == 1
    salvo = json.loads((tmp_path / icp_trincas.ARQUIVO).read_text(encoding="utf-8"))
    assert salvo["premarcacoes"] == payload["premarcacoes"]
    assert icp_trincas.carregar_trincas(tmp_path)["trincas"] == [trinca]
