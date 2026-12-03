"""Trincas do pavimento rígido a partir do ``trinca-detector`` (RDT1-74).

O mesmo modelo usado para achar as juntas (``trinca_junta_limpo_ts.pt``) tem
**duas classes**: ``trinca`` e ``junta`` (``ROTULOS = {1: "trinca", 2: "junta"}``
no ``model_handler`` do projeto externo). Até aqui o ICP só aproveitava a classe
``junta``; este módulo extrai as polilinhas de ``trinca`` da **mesma inferência**
já feita sobre o strip do bloco (sem nova passada de GPU).

Cada trinca é levada para ``km``/``x_m`` no referencial do display (1024 px/m,
igual ao usado pelas placas) e tem a abertura estimada pela **largura da máscara
de probabilidade** do modelo. A abertura é convertida em mm pela calibração
pixel→mm do frame cru (4096×1024 px = 4×2 m) e alimenta a severidade B/M/A de
fissura linear (tipo 7), conforme DNIT 060/2004-PRO, Anexo E.

Limitações (documentadas no card):

* a largura da máscara é uma **estimativa** da abertura; precisa ser conferida
  contra a calibração mm/px (#53) em levantamentos reais;
* o modelo só separa ``trinca`` de ``junta`` — fissura de canto (2), placa
  dividida (3), retração plástica (15) etc. dependem de reclassificação humana;
* as trincas entram como **pré-marcações** revisáveis e não alteram o cálculo
  enquanto não forem confirmadas.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from src.services.icp_calibracao import Calibracao, carregar_calibracao
from src.services.icp_severidade import severidade_fissura_linear

ARQUIVO = "icp_trincas.json"
NORMA = "DNIT 062/2004-PRO"

ROTULO_TRINCA = "trinca"
ROTULO_JUNTA = "junta"
# Índices do modelo externo (``ROTULOS`` do ``model_handler``).
_CLASSE_TRINCA = 1

# A forma é extraída no limiar de detecção (0,8), mas a abertura é medida numa
# máscara mais permissiva para capturar a espessura real da trinca.
LIMIAR_MASCARA_ABERTURA = 0.5
_PASSO_PX = 0.25
_MAX_ABERTURA_PX = 120.0
# Acima disto a "largura" já é mancha/ruído, não abertura de fissura.
_MAX_ABERTURA_MM = 200.0

# Coordenadas das placas (``poligono``) estão no display: 1024 px/m.
_MM_POR_PX_DISPLAY = 1000.0 / 1024.0

CONCEITOS_POR_TIPO = {7: "Fissuras lineares"}


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def inferir_formas_com_probabilidade(
    modelo: Any, imagem: np.ndarray, limiar: float
) -> tuple[list[dict[str, Any]], np.ndarray | None]:
    """Roda o modelo uma vez e devolve formas de trinca+junta e o mapa de prob.

    Usa os métodos públicos do ``ModelHandler`` (``probabilidade`` e
    ``polilinhas``) para não descartar a máscara — necessária para medir a
    abertura. Se o provedor não expuser o handler (ex.: fakes de teste ou uma
    versão futura), cai para ``detectar`` e devolve ``prob=None`` (sem abertura).
    """
    handler = getattr(modelo, "_handler", None)
    probabilidade = getattr(handler, "probabilidade", None)
    polilinhas = getattr(handler, "polilinhas", None)
    if not (callable(probabilidade) and callable(polilinhas)):
        return modelo.detectar(imagem), None

    try:
        prob = probabilidade(imagem)
    except Exception:  # pragma: no cover - fallback defensivo
        return modelo.detectar(imagem), None

    do_sensor = bool(imagem.ndim >= 2 and imagem.shape[1] == 4096)
    formas: list[dict[str, Any]] = []
    for indice, rotulo in ((_CLASSE_TRINCA, ROTULO_TRINCA), (2, ROTULO_JUNTA)):
        if indice >= prob.shape[0]:
            continue
        for pontos in polilinhas(prob[indice] >= limiar, do_sensor):
            formas.append(
                {
                    "confidence": "1.0",
                    "label": rotulo,
                    "type": "polyline",
                    "points": [round(float(valor), 1) for valor in pontos.ravel()],
                }
            )
    return formas, prob


def _raio_mm(
    mascara: np.ndarray,
    x: float,
    y: float,
    nx: float,
    ny: float,
    mm_por_px_x: float,
    mm_por_px_y: float,
) -> float:
    """Percorre a máscara a partir do esqueleto na direção normal (em mm)."""
    altura, largura = mascara.shape[:2]
    mm_por_px = math.hypot(nx * mm_por_px_x, ny * mm_por_px_y)
    distancia = 0.0
    while distancia < _MAX_ABERTURA_PX:
        passo = distancia + _PASSO_PX
        px = int(round(x + nx * passo))
        py = int(round(y + ny * passo))
        if not (0 <= px < largura and 0 <= py < altura):
            break
        if not mascara[py, px]:
            break
        distancia = passo
    return distancia * mm_por_px


def medir_abertura_mm(
    mascara: np.ndarray,
    pontos: np.ndarray,
    *,
    mm_por_px_x: float,
    mm_por_px_y: float,
) -> float | None:
    """Estima a abertura (mm) pela espessura perpendicular da máscara.

    Amostra a polilinha (que vem do esqueleto da máscara) e mede, dos dois lados
    de cada ponto, quanto a máscara continua na direção normal. Usa a **mediana**
    das amostras para reduzir o efeito de pontas/ruído.
    """
    pontos = np.asarray(pontos, dtype=float).reshape(-1, 2)
    if mascara.size == 0 or len(pontos) < 2:
        return None

    larguras: list[float] = []
    for indice in range(len(pontos)):
        anterior = pontos[max(0, indice - 1)]
        seguinte = pontos[min(len(pontos) - 1, indice + 1)]
        tangente = seguinte - anterior
        norma = float(np.hypot(*tangente))
        if norma == 0:
            continue
        tx, ty = tangente / norma
        nx, ny = -ty, tx
        x, y = pontos[indice]
        positiva = _raio_mm(mascara, x, y, nx, ny, mm_por_px_x, mm_por_px_y)
        negativa = _raio_mm(mascara, x, y, -nx, -ny, mm_por_px_x, mm_por_px_y)
        largura = positiva + negativa
        if 0 < largura <= _MAX_ABERTURA_MM:
            larguras.append(largura)

    if not larguras:
        return None
    return round(float(np.median(larguras)), 2)


def _polilinha_display(
    pontos: np.ndarray, *, escala: float, y0_global: float
) -> np.ndarray:
    display = np.array(pontos, dtype=float).reshape(-1, 2).copy()
    display[:, 1] = y0_global + display[:, 1] * escala
    return display


def _confianca(forma: dict[str, Any]) -> float | None:
    try:
        return float(forma.get("confidence"))
    except (TypeError, ValueError):
        return None


def extrair_trincas(
    formas: list[dict[str, Any]],
    prob: np.ndarray | None,
    *,
    escala: float,
    y0_global: float,
    km0: float,
    bloco_indice: int | None = None,
    calibracao: Calibracao | None = None,
    limiar_mascara: float = LIMIAR_MASCARA_ABERTURA,
) -> list[dict[str, Any]]:
    """Converte as formas ``trinca`` em registros com km/x_m, abertura e severidade."""
    calibracao = calibracao or carregar_calibracao()
    mascara = None
    if prob is not None and prob.shape[0] > _CLASSE_TRINCA:
        mascara = prob[_CLASSE_TRINCA] >= limiar_mascara

    trincas: list[dict[str, Any]] = []
    for forma in formas:
        if forma.get("label") != ROTULO_TRINCA:
            continue
        pontos = np.asarray(forma.get("points") or [], dtype=float).reshape(-1, 2)
        if len(pontos) < 2:
            continue

        abertura = (
            medir_abertura_mm(
                mascara,
                pontos,
                mm_por_px_x=calibracao.mm_por_px_x,
                mm_por_px_y=calibracao.mm_por_px_y,
            )
            if mascara is not None
            else None
        )
        severidade = (
            severidade_fissura_linear(abertura) if abertura is not None else None
        )

        display = _polilinha_display(pontos, escala=escala, y0_global=y0_global)
        kms = km0 + display[:, 1] * _MM_POR_PX_DISPLAY / 1_000_000.0
        x_ms = display[:, 0] * _MM_POR_PX_DISPLAY / 1000.0

        trincas.append(
            {
                "bloco_indice": bloco_indice,
                # Coordenadas no display da viagem (1024 px/m), como as placas.
                "pontos": [
                    [round(float(x), 1), round(float(y), 1)] for x, y in display
                ],
                # Referencial métrico para associar a placas.
                "pontos_m": [
                    {"x_m": round(float(x), 3), "km": round(float(km), 6)}
                    for x, km in zip(x_ms, kms)
                ],
                "km": round(float(np.mean(kms)), 6),
                "km_inicio": round(float(np.min(kms)), 6),
                "km_fim": round(float(np.max(kms)), 6),
                "x_m_inicio": round(float(np.min(x_ms)), 3),
                "x_m_fim": round(float(np.max(x_ms)), 3),
                "abertura_mm": abertura,
                "severidade": severidade,
                "confianca": _confianca(forma),
            }
        )
    return trincas


def _bbox(pontos: list[list[float]]) -> tuple[float, float, float, float]:
    xs = [float(p[0]) for p in pontos]
    ys = [float(p[1]) for p in pontos]
    return min(xs), min(ys), max(xs), max(ys)


def _box_normalizado(
    pontos: list[list[float]], placa: dict[str, Any]
) -> dict[str, float] | None:
    """Normaliza a caixa da trinca no bbox do polígono da placa (0..1)."""
    poligono = placa.get("poligono") or []
    if len(poligono) < 3 or not pontos:
        return None
    x0, y0, x1, y1 = _bbox(poligono)
    largura, altura = x1 - x0, y1 - y0
    if largura <= 0 or altura <= 0:
        return None
    tx0, ty0, tx1, ty1 = _bbox(pontos)

    def _clamp(valor: float) -> float:
        return round(max(0.0, min(1.0, valor)), 4)

    return {
        "x": _clamp((tx0 - x0) / largura),
        "y": _clamp((ty0 - y0) / altura),
        "w": _clamp((tx1 - tx0) / largura),
        "h": _clamp((ty1 - ty0) / altura),
    }


def _uniao_boxes(boxes: list[dict[str, float]]) -> dict[str, float] | None:
    if not boxes:
        return None
    x0 = min(box["x"] for box in boxes)
    y0 = min(box["y"] for box in boxes)
    x1 = max(box["x"] + box["w"] for box in boxes)
    y1 = max(box["y"] + box["h"] for box in boxes)
    return {
        "x": round(x0, 4),
        "y": round(y0, 4),
        "w": round(x1 - x0, 4),
        "h": round(y1 - y0, 4),
    }


def _placa_contem(placa: dict[str, Any], trinca: dict[str, Any]) -> int:
    """Nº de pontos da trinca dentro do bbox métrico (km × x_m) da placa."""
    km_ini = float(placa.get("km_inicio") or 0.0)
    km_fim = float(placa.get("km_fim") or 0.0)
    xs = [float(p["x_m"]) for p in placa.get("poligono_m") or []]
    if km_fim < km_ini:
        km_ini, km_fim = km_fim, km_ini
    if not xs:
        return 0
    x_ini, x_fim = min(xs), max(xs)
    total = 0
    for ponto in trinca.get("pontos_m") or []:
        km = float(ponto["km"])
        x_m = float(ponto["x_m"])
        if km_ini - 1e-6 <= km <= km_fim + 1e-6 and x_ini - 1e-6 <= x_m <= x_fim + 1e-6:
            total += 1
    return total


def associar_placas(
    trincas: list[dict[str, Any]], inventario: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Agrupa as trincas por placa e devolve pré-marcações T7 revisáveis.

    Várias trincas na mesma placa viram **uma** pré-marcação (o ICP conta a placa
    afetada, não o número de ramos), com todas as caixas em ``formas`` e a maior
    abertura como severidade da placa.
    """
    placas = (inventario or {}).get("placas") or []
    if not placas or not trincas:
        return []

    por_placa: dict[str, list[tuple[dict[str, Any], dict[str, float]]]] = {}
    for trinca in trincas:
        melhor: tuple[int, dict[str, Any]] | None = None
        for placa in placas:
            cobertura = _placa_contem(placa, trinca)
            if cobertura and (melhor is None or cobertura > melhor[0]):
                melhor = (cobertura, placa)
        if melhor is None:
            continue
        placa = melhor[1]
        box = _box_normalizado(trinca.get("pontos") or [], placa)
        if box is None:
            continue
        por_placa.setdefault(str(placa.get("id")), []).append((trinca, box))

    premarcacoes: list[dict[str, Any]] = []
    for placa in placas:
        itens = por_placa.get(str(placa.get("id")))
        if not itens:
            continue
        aberturas = [
            float(trinca["abertura_mm"])
            for trinca, _ in itens
            if trinca.get("abertura_mm") is not None
        ]
        abertura_max = max(aberturas) if aberturas else None
        severidade = (
            severidade_fissura_linear(abertura_max)
            if abertura_max is not None
            else None
        )
        boxes = [box for _, box in itens]
        confiancas = [
            float(trinca["confianca"])
            for trinca, _ in itens
            if trinca.get("confianca") is not None
        ]
        premarcacoes.append(
            {
                "id": f"{placa['id']}-T7",
                "placa_id": str(placa.get("id")),
                "amostra_id": placa.get("amostra_id"),
                "km": placa.get("km"),
                "origem": "auto",
                "confianca": {
                    "detector": round(max(confiancas), 4) if confiancas else None,
                    "classificador": None,
                },
                "status": "pendente",
                "tipo": 7,
                "severidade": severidade,
                "severidade_pendente": severidade is None,
                "dedutivel": True,
                "revisao_pendente": True,
                "geometria": (
                    {"abertura_mm": round(abertura_max, 2)}
                    if abertura_max is not None
                    else None
                ),
                "box": _uniao_boxes(boxes),
                "formas": boxes,
                "trincas": len(itens),
            }
        )
    return premarcacoes


def _resumo(
    trincas: list[dict[str, Any]], premarcacoes: list[dict[str, Any]]
) -> dict[str, Any]:
    por_severidade: dict[str, int] = {}
    for item in premarcacoes:
        chave = str(item.get("severidade") or "—")
        por_severidade[chave] = por_severidade.get(chave, 0) + 1
    return {
        "total_trincas": len(trincas),
        "placas_com_trinca": len(premarcacoes),
        "por_severidade": por_severidade,
    }


def gerar_trincas(
    destino: Path,
    *,
    trincas: list[dict[str, Any]],
    inventario: dict[str, Any] | None,
) -> dict[str, Any]:
    """Associa as trincas às placas, monta as pré-marcações T7 e persiste o JSON."""
    destino = Path(destino)
    premarcacoes = associar_placas(trincas, inventario)
    payload = {
        "norma": NORMA,
        "gerado_em": _agora(),
        "parametros": {
            "limiar_mascara_abertura": LIMIAR_MASCARA_ABERTURA,
            "abertura_max_mm": _MAX_ABERTURA_MM,
        },
        "resumo": _resumo(trincas, premarcacoes),
        "trincas": trincas,
        "premarcacoes": premarcacoes,
    }
    (destino / ARQUIVO).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def carregar_trincas(base: Path) -> dict[str, Any] | None:
    caminho = Path(base) / ARQUIVO
    if not caminho.is_file():
        return None
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
