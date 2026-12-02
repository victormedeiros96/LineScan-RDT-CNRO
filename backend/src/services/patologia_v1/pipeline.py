"""Pipeline vendorizado de patologias em pavimento rígido (detecção + classificação).

Código copiado do pacote ``patologia-pavimento-v1`` (v1.0.0) para dentro deste
repositório — o repositório de origem não é dependência e pode ser removido. Ver
``modelos/icp/NOTICE`` para origem e licença.

Diferenças em relação ao original:

* os modelos (detector e classificador) são **injetados** em vez de instanciados
  no construtor, para permitir carregamento via ``ModelManager`` (lazy +
  refcount + TTL, RDT1-16);
* ``carregar`` adquire os pesos pelo ``ModelManager`` e devolve o pipeline com
  as alças para liberação em ``close``;
* ``device`` é opcional (quando ``None`` o Ultralytics escolhe automaticamente).

Uso:

    from src.services.patologia_v1 import carregar_pipeline

    with carregar_pipeline(modelos_dir, config.patologia) as pipe:
        dets = pipe.predict(image_bgr)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

IOS_CONTAIN = 0.5
MAX_AREA_RATIO = 0.6
CROP_PAD = 0.25


class Detection:
    """Uma detecção classificada: caixa, confiança do detector e classe do crop."""

    __slots__ = ("box", "det_conf", "label", "cls_conf")

    def __init__(
        self,
        box: tuple[float, float, float, float],
        det_conf: float,
        label: str,
        cls_conf: float,
    ):
        self.box = box
        self.det_conf = det_conf
        self.label = label
        self.cls_conf = cls_conf

    def __repr__(self) -> str:  # pragma: no cover - conveniência de debug
        return (
            f"Detection(box={self.box!r}, det_conf={self.det_conf:.3f}, "
            f"label={self.label!r}, cls_conf={self.cls_conf:.3f})"
        )


def _area(b: Any) -> float:
    return max(0.0, float(b[2]) - float(b[0])) * max(0.0, float(b[3]) - float(b[1]))


def _inter_over_smaller(a: Any, b: Any) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    i = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    s = min(_area(a), _area(b))
    return i / s if s > 0 else 0.0


def suppress_contained(
    boxes: Any,
    scores: Any,
    ios_thr: float = IOS_CONTAIN,
    max_area_ratio: float = MAX_AREA_RATIO,
) -> list[int]:
    """Remove a caixa menor quando >= ``ios_thr`` dela está dentro de uma maior.

    Evita "patologia dentro de patologia" (detecções aninhadas redundantes).
    """
    if len(boxes) == 0:
        return []
    order = np.argsort([-_area(b) for b in boxes])
    keep: list[int] = []
    for i in order:
        drop = False
        for j in keep:
            if _area(boxes[i]) > max_area_ratio * _area(boxes[j]):
                continue
            if _inter_over_smaller(boxes[i], boxes[j]) >= ios_thr:
                drop = True
                break
        if not drop:
            keep.append(int(i))
    return keep


class PatologiaPipeline:
    """Detector de patologia (classe única) + classificador do crop."""

    def __init__(
        self,
        det: Any,
        cls: Any,
        *,
        device: str | None = None,
        conf: float = 0.40,
        imgsz: int = 1024,
        cls_imgsz: int = 224,
        crop_pad: float = CROP_PAD,
        ios_contain: float = IOS_CONTAIN,
        area_ratio: float = MAX_AREA_RATIO,
        suppress_contained_boxes: bool = True,
        leases: list[Any] | None = None,
    ):
        self.det = det
        self.cls = cls
        self.device = device
        self.conf = conf
        self.imgsz = imgsz
        self.cls_imgsz = cls_imgsz
        self.crop_pad = crop_pad
        self.ios_contain = ios_contain
        self.area_ratio = area_ratio
        self.suppress = suppress_contained_boxes
        self._leases: list[Any] = list(leases or [])

    @classmethod
    def carregar(
        cls,
        modelos_dir: Path | str,
        config: Any,
        *,
        manager: Any | None = None,
        loader: Any | None = None,
        device: str | None = None,
    ) -> "PatologiaPipeline":
        """Adquire detector e classificador pelo ``ModelManager``.

        ``config`` é a configuração ``patologia`` (dict ou objeto com
        ``detector``/``classificador``). ``loader`` permite injetar o carregador
        nos testes; por padrão usa ``model_lifecycle.load_model``.
        """
        from src.services.model_lifecycle import get_model_manager, load_model

        cfg = _config_dict(config)
        manager = manager or get_model_manager()
        loader = loader or (lambda p: load_model(p))
        base = Path(modelos_dir)
        det_path = base / cfg["detector"]["arquivo"]
        cls_path = base / cfg["classificador"]["arquivo"]

        leases = [
            manager.acquire(det_path, lambda p=det_path: loader(p)),
            manager.acquire(cls_path, lambda p=cls_path: loader(p)),
        ]
        try:
            return cls(
                leases[0].model,
                leases[1].model,
                device=device,
                conf=float(cfg["detector"].get("conf", 0.40)),
                imgsz=int(cfg["detector"].get("imgsz", 1024)),
                cls_imgsz=int(cfg["classificador"].get("imgsz", 224)),
                crop_pad=float(cfg.get("crop_pad", CROP_PAD)),
                ios_contain=float(cfg.get("ios_contain", IOS_CONTAIN)),
                area_ratio=float(cfg.get("area_ratio", MAX_AREA_RATIO)),
                leases=leases,
            )
        except Exception:
            for lease in leases:
                lease.release()
            raise

    def close(self) -> None:
        for lease in self._leases:
            lease.release()
        self._leases.clear()

    def __enter__(self) -> "PatologiaPipeline":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _predict_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if self.device:
            kwargs["device"] = self.device
        return kwargs

    def _crop(self, img: np.ndarray, box: Any) -> np.ndarray | None:
        x1, y1, x2, y2 = (float(v) for v in box[:4])
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        s = max(x2 - x1, y2 - y1) * (1 + 2 * self.crop_pad)
        h, w = img.shape[:2]
        sx1, sy1 = int(max(0, cx - s / 2)), int(max(0, cy - s / 2))
        sx2, sy2 = int(min(w, cx + s / 2)), int(min(h, cy + s / 2))
        if sx2 - sx1 < 8 or sy2 - sy1 < 8:
            return None
        return cv2.resize(img[sy1:sy2, sx1:sx2], (self.cls_imgsz, self.cls_imgsz))

    def predict(self, image_bgr: np.ndarray) -> list[Detection]:
        """Recebe imagem BGR (OpenCV) e devolve as detecções classificadas."""
        boxes = np.zeros((0, 4))
        scores = np.zeros(0)
        result = self.det.predict(
            image_bgr,
            conf=self.conf,
            imgsz=self.imgsz,
            verbose=False,
            **self._predict_kwargs(),
        )[0]
        if result.boxes is not None and len(result.boxes):
            boxes = result.boxes.xyxy.cpu().numpy()
            scores = result.boxes.conf.cpu().numpy()
        if self.suppress and len(boxes) > 1:
            keep = suppress_contained(boxes, scores, self.ios_contain, self.area_ratio)
            boxes, scores = boxes[keep], scores[keep]

        crops: list[np.ndarray] = []
        valid: list[Any] = []
        for b in boxes:
            crop = self._crop(image_bgr, b)
            if crop is not None:
                crops.append(crop)
                valid.append(b)

        out: list[Detection] = []
        if crops:
            predictions = self.cls.predict(
                crops,
                imgsz=self.cls_imgsz,
                verbose=False,
                **self._predict_kwargs(),
            )
            for b, score, result_cls in zip(valid, scores, predictions):
                top1 = int(result_cls.probs.top1)
                label = self.cls.names[top1] if hasattr(self.cls, "names") else str(top1)
                out.append(
                    Detection(
                        box=tuple(float(v) for v in b[:4]),
                        det_conf=float(score),
                        label=label,
                        cls_conf=float(result_cls.probs.top1conf),
                    )
                )
        return out

    def predict_path(self, path: str | Path) -> list[Detection]:
        img = cv2.imread(str(path))
        if img is None:
            raise FileNotFoundError(path)
        return self.predict(img)

    @staticmethod
    def annotate(image_bgr: np.ndarray, dets: list[Detection]) -> np.ndarray:
        vis = image_bgr.copy()
        colors = {
            "panela": (0, 0, 255),
            "remendo": (0, 200, 0),
            "otherwise": (255, 160, 0),
        }
        for det in dets:
            x1, y1, x2, y2 = [int(round(v)) for v in det.box]
            col = colors.get(det.label, (255, 255, 0))
            cv2.rectangle(vis, (x1, y1), (x2, y2), col, 2)
            cv2.putText(
                vis,
                f"{det.label} {det.cls_conf:.2f}",
                (x1 + 3, max(14, y1 - 5)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                col,
                1,
                cv2.LINE_AA,
            )
        return vis


def _config_dict(config: Any) -> dict[str, Any]:
    """Normaliza a configuração ``patologia`` para um dict simples."""
    if isinstance(config, dict):
        return config
    if hasattr(config, "model_dump"):
        return config.model_dump()
    raise TypeError(f"configuração de patologia inválida: {type(config)!r}")


def carregar_pipeline(
    modelos_dir: Path | str,
    config: Any,
    *,
    manager: Any | None = None,
    loader: Any | None = None,
    device: str | None = None,
) -> PatologiaPipeline:
    """Atalho para ``PatologiaPipeline.carregar``."""
    return PatologiaPipeline.carregar(
        modelos_dir, config, manager=manager, loader=loader, device=device
    )
