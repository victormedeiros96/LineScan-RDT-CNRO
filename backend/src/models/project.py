from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class SubModelo(BaseModel):
    nome: str = Field(..., description="Nome interno do sub-modelo (ex: trincas, panelas)")
    arquivo: str = Field(..., description="Nome do arquivo .onnx")
    classes: dict[int, str] = Field(..., description="Mapping id -> nome da classe")
    janela: list[int] = Field(default=[1024, 1024], description="Tamanho da janela [largura, altura] em pixels")
    stride: list[int] = Field(default=[512, 512], description="Passo do sliding [x, y] em pixels")


class PatologiaEtapa(BaseModel):
    """Pesos de uma etapa do pipeline de patologias (detector ou classificador)."""

    arquivo: str = Field(..., description="Nome do arquivo de pesos (.pt/.onnx)")
    classes: dict[int, str] = Field(default_factory=dict, description="Mapping id -> nome da classe")
    imgsz: int = Field(default=1024, description="Resolução de entrada da etapa")


class PatologiaDetector(PatologiaEtapa):
    conf: float = Field(default=0.40, description="Limiar de confiança do detector")
    nms_iou: float = Field(default=0.50, description="IoU do NMS do detector")


class PatologiaConfig(BaseModel):
    """Configuração do pipeline de dois estágios (detector + classificador)."""

    nome: str = Field(..., description="Nome do pacote de modelos")
    versao: str = Field(..., description="Versão do pacote de modelos")
    detector: PatologiaDetector
    classificador: PatologiaEtapa
    crop_pad: float = Field(default=0.25, description="Margem do crop (lado = max(w,h)*(1+2*pad))")
    ios_contain: float = Field(default=0.5, description="Limiar de supressão de caixas aninhadas")
    area_ratio: float = Field(default=0.6, description="Razão de área para supressão de aninhadas")


class ModelConfig(BaseModel):
    nome: str = Field(..., description="Nome de exibição do modelo na interface")
    arquivo: str = Field(default="", description="Nome do arquivo .onnx (para modelo único)")
    classes: dict[int, str] = Field(default_factory=dict, description="Mapping id -> nome da classe")
    modelos: list[SubModelo] = Field(default_factory=list, description="Sub-modelos (para multi-modelo tipo IGG)")
    cores: dict[str, str] = Field(default_factory=dict, description="Cor hex por classe")
    input_shape: list[int] = Field(default=[1, 3, 640, 640])
    area_minima: dict[str, int] = Field(default_factory=dict, description="Área mínima em pixels por classe")
    patologia: PatologiaConfig | None = Field(
        default=None,
        description="Pipeline de dois estágios de patologias (detector + classificador) do rígido",
    )
    catalogo: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Catálogo de classes do ICP: rótulo -> {tipo, severidade}",
    )


class ModeloInfo(BaseModel):
    tipo: str  # "igg" ou "icp"
    pasta: Path
    config: ModelConfig


class Projeto(BaseModel):
    nome: str
    pasta: Path
    modelos_selecionados: list[str] = Field(default_factory=list)
