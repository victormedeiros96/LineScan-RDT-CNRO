"""Resolução do caminho de `modelos/icp/config.json` (regressão de deploy).

No container o código fica em `/app/src/services` e o config em
`/app/modelos/icp/config.json`; o índice fixo de `Path.parents` resolvia para
`/modelos/icp/config.json`. Estes testes garantem que a resolução é por
precedência e nunca cai no caminho errado.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.services.icp_calibracao import carregar_calibracao
from src.services.icp_catalogo import carregar_catalogo
from src.services.icp_config import caminho_config_icp

_CONFIG_MINIMO = {
    "calibracao": {
        "largura_frame_px": 4096,
        "altura_frame_px": 1024,
        "largura_frame_m": 4,
        "altura_frame_m": 2,
    }
}


def _criar_config(base: Path) -> Path:
    caminho = base / "modelos" / "icp" / "config.json"
    caminho.parent.mkdir(parents=True)
    caminho.write_text(json.dumps(_CONFIG_MINIMO), encoding="utf-8")
    return caminho


@pytest.fixture(autouse=True)
def _limpar_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ICP_CONFIG_PATH", raising=False)
    monkeypatch.delenv("MODELOS_DIR", raising=False)


def test_padrao_resolve_arquivo_existente_do_repo() -> None:
    caminho = caminho_config_icp()
    assert caminho.is_file(), caminho
    assert caminho.parent.name == "icp"
    assert caminho != Path("/modelos/icp/config.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assert "catalogo" in dados and "calibracao" in dados


def test_modelos_dir_tem_precedencia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caminho = _criar_config(tmp_path)
    monkeypatch.setenv("MODELOS_DIR", str(tmp_path / "modelos"))
    assert caminho_config_icp() == caminho
    # Consumidores usam o override e não o caminho fixo quebrado.
    assert carregar_calibracao().mm_por_px_x == pytest.approx(4000.0 / 4096.0)


def test_icp_config_path_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caminho = _criar_config(tmp_path)
    monkeypatch.setenv("ICP_CONFIG_PATH", str(caminho))
    assert caminho_config_icp() == caminho


def test_sem_env_usa_ancestral_do_codigo() -> None:
    # Sem env: acha o `modelos/icp/config.json` subindo pelos ancestrais do
    # próprio módulo (funciona no repo e em `/app`).
    caminho = caminho_config_icp()
    assert caminho.is_file()
    assert carregar_catalogo(), "catálogo deve carregar do config do repo"
