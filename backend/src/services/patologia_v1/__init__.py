"""Pipeline de patologias do rígido (vendorizado de patologia-pavimento-v1).

Exporta o pipeline, a estrutura de detecção e o atalho de carregamento via
``ModelManager``.
"""

from .pipeline import (
    Detection,
    PatologiaPipeline,
    carregar_pipeline,
    suppress_contained,
)

__all__ = [
    "Detection",
    "PatologiaPipeline",
    "carregar_pipeline",
    "suppress_contained",
]
__version__ = "1.0.0"
