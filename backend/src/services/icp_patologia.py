"""Detecção de patologias por placa do ICP (RDT1-65).

Roda o pipeline vendorizado ``patologia_v1`` sobre as **ROIs por placa** geradas
pela etapa de placas (``icp_rois/``), de modo que cada detecção já fica associada
a uma placa/amostra. As detecções são persistidas em ``icp_patologias.json`` e
**não** alimentam o cálculo do ICP (a pré-marcação é assunto da #66).

Norma de referência: DNIT 060/2004-PRO (inspeção visual) e DNIT 062/2004-PRO.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.services.model_loader import listar_modelos
from src.services.patologia_v1 import carregar_pipeline

logger = logging.getLogger(__name__)

NORMA = "DNIT 060/2004-PRO"
ARQUIVO = "icp_patologias.json"
DIRETORIO_ROIS = "icp_rois"
PX_POR_METRO = 1024.0  # display da faixa: 1024 px/m nos dois eixos


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _config_patologia(modelos_dir: Path) -> tuple[Any, dict[str, Any]]:
    """Localiza o modelo ``icp`` e devolve (config patologia, cabeçalho)."""
    modelos = listar_modelos(Path(modelos_dir))
    icp = next((m for m in modelos if m.tipo == "icp"), None)
    if icp is None or icp.config.patologia is None:
        raise ValueError("modelo ICP/patologia não configurado")
    cfg = icp.config.patologia
    return cfg, {
        "nome": cfg.nome,
        "versao": cfg.versao,
        "detector": cfg.detector.arquivo,
        "classificador": cfg.classificador.arquivo,
    }


def _deteccao_para_dict(det: Any, placa: dict[str, Any]) -> dict[str, Any]:
    x1, y1, x2, y2 = (float(v) for v in det.box[:4])
    area_px = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    return {
        "placa_id": placa.get("id"),
        "amostra_id": placa.get("amostra_id"),
        "km": placa.get("km"),
        "classe": det.label,
        "det_conf": round(float(det.det_conf), 4),
        "cls_conf": round(float(det.cls_conf), 4),
        "box": [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)],
        "area_px": round(area_px, 2),
        "area_m2": round(area_px / (PX_POR_METRO * PX_POR_METRO), 6),
    }


def _resumo(deteccoes: list[dict[str, Any]], total_placas: int) -> dict[str, Any]:
    por_classe: dict[str, int] = {}
    for det in deteccoes:
        por_classe[det["classe"]] = por_classe.get(det["classe"], 0) + 1
    placas_com = {det["placa_id"] for det in deteccoes}
    return {
        "total_placas": total_placas,
        "placas_com_deteccao": len(placas_com),
        "total_deteccoes": len(deteccoes),
        "por_classe": por_classe,
    }


def detectar_patologias_placas(
    destino: Path,
    inventario: dict[str, Any],
    modelos_dir: Path,
    *,
    pipeline: Any | None = None,
    manager: Any | None = None,
    loader: Any | None = None,
    device: str | None = None,
) -> dict[str, Any]:
    """Roda o pipeline nas ROIs das placas e grava ``icp_patologias.json``.

    ``pipeline`` permite injetar um pipeline já construído (testes). Sem ele, o
    pipeline é carregado via ``ModelManager``. Retorna o payload persistido.
    """
    import cv2  # import local: dependência pesada, mantém o módulo leve

    destino = Path(destino)
    rois_dir = destino / DIRETORIO_ROIS
    cfg, cabecalho = _config_patologia(Path(modelos_dir))
    icp_dir = Path(modelos_dir) / "icp"

    proprio = pipeline is None
    if proprio:
        pipeline = carregar_pipeline(
            icp_dir, cfg, manager=manager, loader=loader, device=device
        )

    placas = inventario.get("placas") or []
    deteccoes: list[dict[str, Any]] = []
    try:
        for placa in placas:
            roi = placa.get("roi") or {}
            nome = roi.get("arquivo")
            if not nome:
                continue
            caminho = rois_dir / nome
            if not caminho.is_file():
                continue
            imagem = cv2.imread(str(caminho))
            if imagem is None:
                continue
            for det in pipeline.predict(imagem):
                deteccoes.append(_deteccao_para_dict(det, placa))
    finally:
        if proprio:
            close = getattr(pipeline, "close", None)
            if callable(close):
                close()

    payload = {
        "norma": NORMA,
        "modelo": cabecalho,
        "gerado_em": _agora(),
        "resumo": _resumo(deteccoes, len(placas)),
        "deteccoes": deteccoes,
    }
    (destino / ARQUIVO).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def carregar_patologias(base: Path) -> dict[str, Any] | None:
    caminho = Path(base) / ARQUIVO
    if not caminho.is_file():
        return None
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
