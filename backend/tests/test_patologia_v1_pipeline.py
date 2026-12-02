"""Testes unitários do pipeline vendorizado de patologias (RDT1-63).

Usa modelos falsos (sem Ultralytics) para validar a lógica de dois estágios:
supressão de caixas aninhadas, crop 1,5× e classificação do recorte.
"""

from __future__ import annotations

import numpy as np

from src.services.patologia_v1 import PatologiaPipeline, suppress_contained


class _Array:
    def __init__(self, data):
        self._data = np.asarray(data)

    def cpu(self):
        return self

    def numpy(self):
        return self._data

    def __len__(self):
        return len(self._data)


class _Boxes:
    def __init__(self, xyxy, conf):
        self.xyxy = _Array(xyxy)
        self.conf = _Array(conf)

    def __len__(self):
        return len(self.xyxy)


class _DetResult:
    def __init__(self, boxes):
        self.boxes = boxes


class _FakeDetector:
    def __init__(self, boxes, conf):
        self._boxes = boxes
        self._conf = conf
        self.calls = 0

    def predict(self, image, **kwargs):
        self.calls += 1
        return [_DetResult(_Boxes(self._boxes, self._conf))]


class _Probs:
    def __init__(self, top1, top1conf):
        self.top1 = top1
        self.top1conf = top1conf


class _ClsResult:
    def __init__(self, top1, top1conf):
        self.probs = _Probs(top1, top1conf)


class _FakeClassifier:
    def __init__(self, labels):
        self.names = {0: "otherwise", 1: "panela", 2: "remendo"}
        self._labels = labels
        self.crops = []

    def predict(self, crops, **kwargs):
        self.crops = crops
        return [_ClsResult(top1, conf) for top1, conf in self._labels]


def test_suppress_contained_remove_caixa_aninhada() -> None:
    boxes = np.array(
        [
            [0, 0, 40, 40],    # externa
            [10, 10, 30, 30],  # interna (>=50% dentro)
            [60, 60, 90, 90],  # separada
        ],
        dtype=float,
    )
    keep = suppress_contained(boxes, np.array([0.9, 0.8, 0.7]))
    assert keep == [0, 2]


def test_pipeline_classifica_crop_e_suprime_aninhada() -> None:
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    det = _FakeDetector(
        boxes=[[10, 10, 50, 50], [12, 12, 40, 40]],
        conf=[0.9, 0.8],
    )
    cls = _FakeClassifier(labels=[(1, 0.95)])

    pipe = PatologiaPipeline(det, cls, crop_pad=0.25, cls_imgsz=224)
    dets = pipe.predict(img)

    assert det.calls == 1
    assert len(dets) == 1
    assert dets[0].label == "panela"
    assert dets[0].cls_conf == 0.95
    assert dets[0].box == (10.0, 10.0, 50.0, 50.0)
    # crop quadrado de lado max(w,h)*(1+2*0.25) = 40*1.5 = 60 -> redimensionado a 224
    assert len(cls.crops) == 1
    assert cls.crops[0].shape[:2] == (224, 224)


def test_pipeline_aproxima_crop_da_borda() -> None:
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    det = _FakeDetector(boxes=[[0, 0, 20, 20]], conf=[0.9])
    cls = _FakeClassifier(labels=[(2, 0.7)])

    pipe = PatologiaPipeline(det, cls, crop_pad=0.25)
    dets = pipe.predict(img)

    assert len(dets) == 1
    assert dets[0].label == "remendo"
    assert len(cls.crops) == 1
