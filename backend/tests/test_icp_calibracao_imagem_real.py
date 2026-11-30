"""Regressão da calibração pixel→mm com imagens linescan reais (RDT1-53).

Usa frames reais de ``dados/left`` apenas para conferir a **geometria de
aquisição**: cada frame é 4096×1024 px = 4×2 m. A dimensão conhecida é a largura
do próprio frame (4 m); medir 4096 px e converter pelos dois caminhos
(``calibrar_por_dimensao`` e ``calibrar_por_frame``) tem de dar o mesmo fator.

O teste é pulado quando a amostra real não está no checkout (o CI não versiona
``dados/``).
"""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from src.services.icp_calibracao import (
    FRAME_ALTURA_PX,
    FRAME_LARGURA_M,
    FRAME_LARGURA_PX,
    calibrar_por_dimensao,
    calibrar_por_frame,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DADOS_LEFT = REPO_ROOT / "dados" / "left"
TOLERANCIA_PX = 1.0


def _dimensoes_bmp(caminho: Path) -> tuple[int, int]:
    """Lê largura/altura do BITMAPINFOHEADER sem depender de Pillow/cv2."""
    with caminho.open("rb") as arquivo:
        cabecalho = arquivo.read(26)
    if cabecalho[:2] != b"BM":
        raise ValueError(f"não é BMP: {caminho}")
    largura, altura = struct.unpack("<ii", cabecalho[18:26])
    return largura, abs(altura)


def _amostras(limite: int = 3) -> list[Path]:
    if not DADOS_LEFT.is_dir():
        return []
    return sorted(DADOS_LEFT.glob("*.bmp"))[:limite]


AMOSTRAS = _amostras()

pytestmark = pytest.mark.skipif(
    not AMOSTRAS, reason="amostra real dados/left ausente no checkout"
)


def test_frames_reais_tem_geometria_do_frame_padrao() -> None:
    """Os frames reais batem com a geometria usada pela calibração padrão."""
    for caminho in AMOSTRAS:
        largura, altura = _dimensoes_bmp(caminho)
        assert largura == FRAME_LARGURA_PX, caminho.name
        assert altura == FRAME_ALTURA_PX, caminho.name


def test_dimensao_conhecida_do_frame_real_da_mesmo_fator() -> None:
    """Medir a largura conhecida (4 m) do frame real reproduz a calibração."""
    for caminho in AMOSTRAS:
        largura, altura = _dimensoes_bmp(caminho)

        do_frame = calibrar_por_frame(largura_px=largura, altura_px=altura)
        por_dimensao = calibrar_por_dimensao(largura, FRAME_LARGURA_M * 1000.0)

        assert por_dimensao == pytest.approx(do_frame.mm_por_px_x)
        # 4 m de largura, em px, volta a 4000 mm +- 1 px.
        assert do_frame.largura_mm(largura) == pytest.approx(
            FRAME_LARGURA_M * 1000.0, abs=TOLERANCIA_PX * do_frame.mm_por_px_x
        )


def test_abertura_de_fissura_12_e_50mm_em_px_no_frame_real() -> None:
    """Converte os limiares de fissura (12/50 mm) para px na escala real."""
    caminho = AMOSTRAS[0]
    largura, altura = _dimensoes_bmp(caminho)
    calibracao = calibrar_por_frame(largura_px=largura, altura_px=altura)

    px_12mm = 12.0 / calibracao.mm_por_px_x
    px_50mm = 50.0 / calibracao.mm_por_px_x
    # ~12,3 px e ~51,2 px na escala de 0,9766 mm/px; margem de 1 px.
    assert px_12mm == pytest.approx(12.288, abs=TOLERANCIA_PX)
    assert px_50mm == pytest.approx(51.2, abs=TOLERANCIA_PX)
