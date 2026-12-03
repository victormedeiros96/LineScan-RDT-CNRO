"""Pré-marcações automáticas de patologias do ICP (RDT1-66).

Converte as detecções de ``icp_patologias.json`` (RDT1-65) em **pré-marcações
pendentes de revisão**, aplicando o mapeamento normativo aprovado na RDT1-64:

* ``remendo`` → **T8** (área > 0,45 m²) ou **T9** (área ≤ 0,45 m²); a severidade
  B/M/A depende do estado do reparo, então pré-marcamos com ``B`` e
  ``severidade_pendente = True`` (o humano confirma/ajusta na #67).
* ``panela`` → **T20 Buracos**: registro complementar, **não dedutível** no ICP.
* ``otherwise`` → descartado.

As pré-marcações **não** entram no cálculo: ficam em ``icp_premarcacoes.json`` até
a revisão (#67). Marcações manuais existentes têm precedência (não duplicamos).

Normas: DNIT 060/2004-PRO (Anexo E, itens 8/9/20), DNIT 061/2004-TER (§3.8/§3.9)
e DNIT 062/2004-PRO.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.services import icp_marcacoes

logger = logging.getLogger(__name__)

NORMA = "DNIT 060/2004-PRO"
ARQUIVO = "icp_premarcacoes.json"
LIMITE_AREA_M2 = 0.45  # DNIT 061/2004-TER §3.8/§3.9

# Mapeamento aprovado (RDT1-64): classe do modelo -> código do ICP.
MAPA_CLASSES = {
    "panela": {"tipo": 20, "dedutivel": False, "descricao": "Buracos (registro)"},
    "remendo": {"tipo_por_area": True, "dedutivel": True, "descricao": "Reparos"},
}
DESCARTAR = {"otherwise"}


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp(valor: float) -> float:
    return max(0.0, min(1.0, float(valor)))


def _box_normalizado(box: Any, roi: dict[str, Any] | None) -> dict[str, float] | None:
    """Normaliza a caixa (px do recorte) para 0..1, para o overlay na UI."""
    if not roi or not box or len(box) < 4:
        return None
    largura = float(roi.get("largura") or 0)
    altura = float(roi.get("altura") or 0)
    if largura <= 0 or altura <= 0:
        return None
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    return {
        "x": round(_clamp(x1 / largura), 4),
        "y": round(_clamp(y1 / altura), 4),
        "w": round(_clamp((x2 - x1) / largura), 4),
        "h": round(_clamp((y2 - y1) / altura), 4),
    }


def _tipo_remendo(area_m2: float) -> int:
    return 8 if float(area_m2) > LIMITE_AREA_M2 else 9


def _rois_por_placa(inventario: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not inventario:
        return {}
    return {
        str(placa.get("id")): (placa.get("roi") or {})
        for placa in inventario.get("placas", [])
    }


def _chave_manual(marcacao: dict[str, Any]) -> tuple[str, int]:
    return (str(marcacao.get("placa_id")), int(marcacao.get("tipo")))


def _carregar_inventario(destino: Path) -> dict[str, Any] | None:
    from src.services import icp_placas

    return icp_placas.carregar_inventario(destino)


def gerar_premarcacoes(
    destino: Path,
    *,
    patologias: dict[str, Any] | None = None,
    inventario: dict[str, Any] | None = None,
    manuais: list[dict[str, Any]] | None = None,
    trincas: list[dict[str, Any]] | None = None,
    limite_area_m2: float = LIMITE_AREA_M2,
) -> dict[str, Any]:
    """Gera e persiste as pré-marcações pendentes da viagem.

    ``patologias``/``inventario``/``manuais`` podem ser injetados (testes); sem
    eles, são lidos de ``icp_patologias.json``, ``icp_placas.json`` e das
    marcações manuais em disco. ``trincas`` (RDT1-74) são as pré-marcações T7 já
    associadas às placas por :mod:`src.services.icp_trincas`; sem elas, tenta
    ``icp_trincas.json``. Reexecutar sobrescreve o artefato (idempotente).
    """
    destino = Path(destino)
    if patologias is None:
        from src.services import icp_patologia

        patologias = icp_patologia.carregar_patologias(destino) or {}
    if inventario is None:
        inventario = _carregar_inventario(destino)
    if manuais is None:
        manuais = icp_marcacoes.listar(destino)
    if trincas is None:
        from src.services import icp_trincas

        payload_trincas = icp_trincas.carregar_trincas(destino)
        trincas = (payload_trincas or {}).get("premarcacoes") or []

    rois = _rois_por_placa(inventario)
    manuais_chaves = {
        _chave_manual(m) for m in manuais if m.get("ativo", True)
    }

    premarcacoes: dict[tuple[str, int], dict[str, Any]] = {}
    registros: list[dict[str, Any]] = []
    registro_contador: dict[str, int] = {}
    descartadas = 0
    ignoradas_manual = 0

    for det in patologias.get("deteccoes", []):
        classe = str(det.get("classe"))
        if classe in DESCARTAR:
            descartadas += 1
            continue

        placa_id = str(det.get("placa_id"))
        roi = rois.get(placa_id)
        box_norm = _box_normalizado(det.get("box"), roi)
        base = {
            "placa_id": placa_id,
            "amostra_id": det.get("amostra_id"),
            "km": det.get("km"),
            "origem": "auto",
            "confianca": {
                "detector": det.get("det_conf"),
                "classificador": det.get("cls_conf"),
            },
            "area_m2": det.get("area_m2"),
            "box": box_norm,
        }

        if classe == "panela":
            n = registro_contador.get(placa_id, 0)
            registro_contador[placa_id] = n + 1
            registros.append(
                {
                    **base,
                    "id": f"{placa_id}-T20-{n}",
                    "status": "pendente",
                    "tipo": 20,
                    "severidade": None,
                    "dedutivel": False,
                    "revisao_pendente": True,
                }
            )
            continue

        if classe != "remendo":
            descartadas += 1
            continue

        tipo = _tipo_remendo(det.get("area_m2") or 0.0)
        if (placa_id, tipo) in manuais_chaves:
            # Marcação manual já cobre esta placa/tipo: manual vence.
            ignoradas_manual += 1
            continue

        chave = (placa_id, tipo)
        candidata = {
            **base,
            "id": f"{placa_id}-T{tipo}",
            "status": "pendente",
            "tipo": tipo,
            "severidade": "B",
            "severidade_pendente": True,
            "dedutivel": True,
            "revisao_pendente": True,
        }
        existente = premarcacoes.get(chave)
        if existente is None or float(candidata["confianca"].get("classificador") or 0) > float(
            existente["confianca"].get("classificador") or 0
        ):
            premarcacoes[chave] = candidata

    # RDT1-74: trincas do trinca-detector já vêm agregadas por placa (tipo 7).
    for item in trincas:
        placa_id = str(item.get("placa_id"))
        tipo = int(item.get("tipo") or 7)
        if (placa_id, tipo) in manuais_chaves:
            ignoradas_manual += 1
            continue
        premarcacoes[(placa_id, tipo)] = dict(item)

    lista = sorted(
        premarcacoes.values(),
        key=lambda item: (str(item.get("amostra_id") or ""), str(item.get("placa_id") or ""), item["tipo"]),
    )

    payload = {
        "norma": NORMA,
        "modelo": patologias.get("modelo"),
        "gerado_em": _agora(),
        "parametros": {"limite_area_m2": limite_area_m2},
        "mapeamento": MAPA_CLASSES,
        "resumo": {
            "premarcacoes": len(lista),
            "registros": len(registros),
            "descartadas": descartadas,
            "ignoradas_por_manual": ignoradas_manual,
        },
        "premarcacoes": lista,
        "registros": registros,
    }
    (destino / ARQUIVO).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def _salvar(base: Path, payload: dict[str, Any]) -> None:
    (Path(base) / ARQUIVO).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _localizar(
    payload: dict[str, Any], premarcacao_id: str
) -> tuple[str | None, dict[str, Any] | None]:
    for grupo in ("premarcacoes", "registros"):
        for item in payload.get(grupo, []):
            if str(item.get("id")) == str(premarcacao_id):
                return grupo, item
    return None, None


def obter(base: Path, premarcacao_id: str) -> dict[str, Any] | None:
    payload = carregar_premarcacoes(base)
    if payload is None:
        return None
    _, item = _localizar(payload, premarcacao_id)
    return item


def _total_amostra(base: Path, amostra_id: Any) -> int:
    inventario = _carregar_inventario(base) or {}
    for amostra in inventario.get("amostras", []):
        if str(amostra.get("id")) == str(amostra_id):
            return len(amostra.get("placas") or [])
    return sum(
        1
        for placa in inventario.get("placas", [])
        if str(placa.get("amostra_id")) == str(amostra_id)
    )


def editar(
    base: Path,
    premarcacao_id: str,
    *,
    tipo: int | None = None,
    severidade: str | None = None,
) -> dict[str, Any]:
    """Edita tipo/severidade de uma pré-marcação dedutível ainda pendente."""
    payload = carregar_premarcacoes(base)
    if payload is None:
        raise LookupError("Pré-marcações não encontradas para esta viagem.")
    grupo, item = _localizar(payload, premarcacao_id)
    if item is None:
        raise LookupError(f"Pré-marcação não encontrada: {premarcacao_id}")
    if grupo != "premarcacoes" or not item.get("dedutivel"):
        raise ValueError("Registros (T20) não entram no cálculo e não são editáveis.")
    if item.get("status") != "pendente":
        raise ValueError("Pré-marcação já revisada.")

    novo_tipo = int(item["tipo"]) if tipo is None else int(tipo)
    if novo_tipo == 7:
        # Fissura linear (trinca-detector): severidade automática, mas o
        # revisor pode corrigir o grau antes de confirmar.
        nova_sev = str(severidade or item.get("severidade") or "").strip().upper()
        if severidade is not None:
            if nova_sev not in ("B", "M", "A"):
                raise ValueError("A severidade deve ser B, M ou A.")
            item["severidade"] = nova_sev
            item["severidade_pendente"] = False
        _salvar(base, payload)
        return item
    if novo_tipo not in (8, 9):
        raise ValueError("O tipo do reparo deve ser 8 (grande) ou 9 (pequeno).")
    if int(item.get("tipo") or 0) == 7:
        raise ValueError("A fissura linear (T7) não vira reparo (T8/T9).")
    nova_sev = str(severidade or item.get("severidade") or "B").strip().upper()
    if nova_sev not in ("B", "M", "A"):
        raise ValueError("A severidade deve ser B, M ou A.")

    item["tipo"] = novo_tipo
    item["severidade"] = nova_sev
    item["severidade_pendente"] = False
    _salvar(base, payload)
    return item


def descartar(base: Path, premarcacao_id: str) -> dict[str, Any]:
    """Marca uma pré-marcação/registro como descartado (não entra no ICP)."""
    payload = carregar_premarcacoes(base)
    if payload is None:
        raise LookupError("Pré-marcações não encontradas para esta viagem.")
    _, item = _localizar(payload, premarcacao_id)
    if item is None:
        raise LookupError(f"Pré-marcação não encontrada: {premarcacao_id}")
    item["status"] = "descartada"
    item["revisao_pendente"] = False
    _salvar(base, payload)
    return item


def confirmar(
    base: Path,
    viagem_nome: str,
    premarcacao_id: str,
    *,
    autor: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Confirma uma pré-marcação e recalcula a amostra (só se dedutível).

    Reparos (T8/T9), fissuras lineares (T7) e demais dedutíveis viram marcação
    real via :mod:`icp_marcacoes` (com ``formas``/``geometria`` da detecção),
    disparando o recálculo da amostra. Buracos (T20) são apenas confirmados como
    registro, sem afetar o cálculo.
    """
    payload = carregar_premarcacoes(base)
    if payload is None:
        raise LookupError("Pré-marcações não encontradas para esta viagem.")
    _, item = _localizar(payload, premarcacao_id)
    if item is None:
        raise LookupError(f"Pré-marcação não encontrada: {premarcacao_id}")
    if item.get("status") == "descartada":
        raise ValueError("Pré-marcação já descartada.")
    if item.get("status") == "confirmada":
        return item, None

    resultado: dict[str, Any] | None = None
    if item.get("dedutivel"):
        total = _total_amostra(base, item.get("amostra_id"))
        if total <= 0:
            raise ValueError("A amostra desta placa não tem placas para calcular.")
        formas = item.get("formas") or ([item["box"]] if item.get("box") else None)
        try:
            marcacao, resultado = icp_marcacoes.adicionar(
                base,
                viagem_nome,
                placa_id=str(item["placa_id"]),
                amostra=str(item["amostra_id"]),
                total_placas=total,
                tipo=int(item["tipo"]),
                severidade=item.get("severidade"),
                km=item.get("km"),
                geometria=item.get("geometria"),
                formas=formas,
                autor=autor,
            )
            item["marcacao_id"] = marcacao.get("id")
        except PermissionError:
            # Já existe marcação igual nesta placa: nada a duplicar.
            pass

    item["status"] = "confirmada"
    item["revisao_pendente"] = False
    item["confirmado_por"] = autor
    item["confirmado_em"] = _agora()
    _salvar(base, payload)
    return item, resultado


def carregar_premarcacoes(base: Path) -> dict[str, Any] | None:
    caminho = Path(base) / ARQUIVO
    if not caminho.is_file():
        return None
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
