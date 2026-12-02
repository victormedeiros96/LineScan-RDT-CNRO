"""Vendorização do pacote patologia_v1 (RDT1-63).

Garante que os pesos, o metadata e a configuração vivem dentro deste repositório
e que os checksums conferem com o ``metadata.json`` original. Também garante que
o pipeline vendorizado não depende do repositório externo.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from src.services.model_loader import listar_modelos

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELOS_DIR = BACKEND_DIR.parent / "modelos"
ICP_DIR = MODELOS_DIR / "icp"

_URL_EXTERNA = re.compile(r"github\.com/victormedeiros96/patologia-pavimento-v1")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _config_patologia():
    icp = next(m for m in listar_modelos(MODELOS_DIR) if m.tipo == "icp")
    assert icp.config.patologia is not None, "config do ICP sem bloco 'patologia'"
    return icp.config.patologia


def test_config_patologia_carrega_no_model_loader() -> None:
    patologia = _config_patologia()
    assert patologia.nome == "patologia_v1"
    assert patologia.versao == "1.0.0"
    assert patologia.detector.classes == {0: "patologia"}
    assert patologia.classificador.classes == {0: "otherwise", 1: "panela", 2: "remendo"}
    assert patologia.detector.imgsz == 1024
    assert patologia.classificador.imgsz == 224


def test_pesos_vendorizados_e_checksums_conferem() -> None:
    metadata = json.loads((ICP_DIR / "metadata.json").read_text(encoding="utf-8"))
    checksums = metadata["checksums"]
    patologia = _config_patologia()

    for arquivo in (patologia.detector.arquivo, patologia.classificador.arquivo):
        caminho = ICP_DIR / arquivo
        assert caminho.is_file(), f"peso ausente: {caminho}"
        assert _sha256(caminho) == checksums[arquivo], f"checksum divergente: {arquivo}"


def test_pipeline_vendorizado_nao_referencia_repo_externo() -> None:
    alvo_config = (ICP_DIR / "config.json").read_text(encoding="utf-8")
    assert not _URL_EXTERNA.search(alvo_config)

    pacote = BACKEND_DIR / "src" / "services" / "patologia_v1"
    for arquivo in pacote.glob("*.py"):
        conteudo = arquivo.read_text(encoding="utf-8")
        assert not _URL_EXTERNA.search(conteudo), f"referência externa em {arquivo}"
