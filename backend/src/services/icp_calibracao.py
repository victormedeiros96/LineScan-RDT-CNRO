"""Calibração pixel→mm das imagens linescan do ICP (RDT1-53).

A severidade automática de 2, 7 e 14 depende de converter pixels em milímetros:
abertura de fissura (12/50 mm), % de área de escamação e contagem de fissuras.

Calibração padrão: o frame bruto do LineScan é **4096 × 1024 px = 4 × 2 m**
(`MM_POR_PX_Y` já usado em `icp_juntas`). O fator fica no
`modelos/icp/config.json` (bloco `calibracao`) e pode ser sobrescrito por
viagem/faixa nos metadados.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

FRAME_LARGURA_PX = 4096
FRAME_ALTURA_PX = 1024
FRAME_LARGURA_M = 4.0
FRAME_ALTURA_M = 2.0
_CAMINHO_PADRAO = (
    Path(__file__).resolve().parents[3] / "modelos" / "icp" / "config.json"
)


@dataclass(frozen=True)
class Calibracao:
    """Fatores de conversão pixel→mm e a origem da calibração."""

    mm_por_px_x: float
    mm_por_px_y: float
    origem: str

    def largura_mm(self, largura_px: float) -> float:
        return float(largura_px) * self.mm_por_px_x

    def altura_mm(self, altura_px: float) -> float:
        return float(altura_px) * self.mm_por_px_y

    def area_mm2(self, largura_px: float, altura_px: float) -> float:
        return self.largura_mm(largura_px) * self.altura_mm(altura_px)

    def para_metadados(self) -> dict[str, object]:
        return {
            "mm_por_px_x": self.mm_por_px_x,
            "mm_por_px_y": self.mm_por_px_y,
            "origem": self.origem,
        }


def _positivo(valor: float, nome: str) -> float:
    valor = float(valor)
    if valor <= 0:
        raise ValueError(f"{nome} deve ser maior que zero")
    return valor


def calibrar_por_frame(
    largura_px: int = FRAME_LARGURA_PX,
    altura_px: int = FRAME_ALTURA_PX,
    largura_m: float = FRAME_LARGURA_M,
    altura_m: float = FRAME_ALTURA_M,
) -> Calibracao:
    """Deriva mm/px a partir do tamanho físico do frame."""
    largura_px = _positivo(largura_px, "largura_px")
    altura_px = _positivo(altura_px, "altura_px")
    largura_m = _positivo(largura_m, "largura_m")
    altura_m = _positivo(altura_m, "altura_m")
    return Calibracao(
        mm_por_px_x=largura_m * 1000.0 / largura_px,
        mm_por_px_y=altura_m * 1000.0 / altura_px,
        origem="frame",
    )


def calibrar_por_dimensao(pixels: float, mm: float) -> float:
    """Fator mm/px a partir de uma dimensão conhecida (alvo/régua)."""
    return _positivo(mm, "mm") / _positivo(pixels, "pixels")


def _overrides(
    base: Calibracao, override: dict[str, object] | None
) -> Calibracao:
    if not override:
        return base
    x = override.get("mm_por_px_x")
    y = override.get("mm_por_px_y")
    if x is None and y is None:
        return base
    return Calibracao(
        mm_por_px_x=_positivo(x, "mm_por_px_x") if x is not None else base.mm_por_px_x,
        mm_por_px_y=_positivo(y, "mm_por_px_y") if y is not None else base.mm_por_px_y,
        origem=str(override.get("origem") or "override"),
    )


def carregar_calibracao(
    config_path: Path | str | None = None,
    override: dict[str, object] | None = None,
) -> Calibracao:
    """Lê o bloco ``calibracao`` do config e aplica override por viagem/faixa."""
    origem = Path(config_path) if config_path is not None else _CAMINHO_PADRAO
    try:
        raw = json.loads(origem.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"config do ICP não encontrado: {origem}") from exc
    bloco = raw.get("calibracao") or {}
    base = calibrar_por_frame(
        largura_px=int(bloco.get("largura_frame_px", FRAME_LARGURA_PX)),
        altura_px=int(bloco.get("altura_frame_px", FRAME_ALTURA_PX)),
        largura_m=float(bloco.get("largura_frame_m", FRAME_LARGURA_M)),
        altura_m=float(bloco.get("altura_frame_m", FRAME_ALTURA_M)),
    )
    return _overrides(base, override)


def aplicar_nos_metadados(
    metadados: dict[str, object],
    calibracao: Calibracao | None = None,
) -> dict[str, object]:
    """Devolve uma cópia dos metadados com o bloco ``calibracao`` anexado."""
    calibracao = calibracao or carregar_calibracao()
    atualizados = dict(metadados)
    atualizados["calibracao"] = calibracao.para_metadados()
    return atualizados
