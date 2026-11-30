"""Testes do catálogo de classes do ICP (RDT1-50)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.services.icp_calculator import DEFEITOS, ITENS_SEM_SEVERIDADE
from src.services.icp_catalogo import (
    carregar_catalogo,
    catalogo,
    listar_classes,
    nome_classe,
    resolver_classe,
)
from src.services.model_loader import listar_modelos

# Tipos cuja severidade vai no rótulo (grupo "classe" da nota do catálogo).
TIPOS_COM_CLASSE = {1, 4, 5, 6, 8, 9, 13, 16, 17, 18, 19}
# Tipos com severidade calculada ou sem severidade (rótulo só com o tipo).
TIPOS_SEM_CLASSE = {2, 3, 7, 10, 11, 12, 14, 15, 20}


def test_catalogo_carrega_todas_as_classes() -> None:
    c = carregar_catalogo()
    assert len(c) == 42
    assert c["T1-B"] == (1, "B")
    assert c["T16-M"] == (16, "M")
    assert c["T2"] == (2, None)
    assert c["T10"] == (10, None)
    assert c["T20"] == (20, None)


def test_classes_cobrem_os_grupos_da_nota() -> None:
    c = carregar_catalogo()
    for classe, (tipo, sev) in c.items():
        if tipo in TIPOS_COM_CLASSE:
            assert sev in ("B", "M", "A"), classe
        else:
            assert tipo in TIPOS_SEM_CLASSE, classe
            assert sev is None, classe


def test_todos_os_tipos_do_calculo_estao_no_catalogo() -> None:
    tipos = {tipo for tipo, _ in carregar_catalogo().values()}
    assert tipos == set(DEFEITOS) | {19, 20}


def test_resolver_normaliza_o_rotulo() -> None:
    assert resolver_classe(" t1-a ") == (1, "A")


def test_classe_desconhecida_falha_explicitamente() -> None:
    with pytest.raises(ValueError, match="desconhecida"):
        resolver_classe("T99")
    with pytest.raises(ValueError, match="desconhecida"):
        resolver_classe("T1-X")


def test_nome_classe_monta_rotulo_canonico() -> None:
    assert nome_classe(7) == "T7"
    assert nome_classe(1, "a") == "T1-A"
    assert nome_classe(16, None) == "T16"


def test_config_inconsistente_falha(tmp_path: Path) -> None:
    caminho = tmp_path / "config.json"
    caminho.write_text(
        json.dumps({"catalogo": {"T1-B": {"tipo": 2, "severidade": "B"}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="não bate"):
        carregar_catalogo(caminho)


def test_config_sem_catalogo_falha(tmp_path: Path) -> None:
    caminho = tmp_path / "config.json"
    caminho.write_text(json.dumps({"classes": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="ausente"):
        carregar_catalogo(caminho)


def test_loader_expoe_o_catalogo_do_icp() -> None:
    modelos_dir = Path(__file__).resolve().parents[2] / "modelos"
    icp = next(m for m in listar_modelos(modelos_dir) if m.tipo == "icp")
    assert icp.config.catalogo["T2"] == {"tipo": 2, "severidade": None}
    assert icp.config.catalogo["T1-A"] == {"tipo": 1, "severidade": "A"}


def test_itens_sem_severidade_nao_tem_sufixo() -> None:
    for classe, (tipo, sev) in catalogo().items():
        if tipo in ITENS_SEM_SEVERIDADE:
            assert sev is None
            assert classe == f"T{tipo}"
    assert set(listar_classes()) == set(catalogo())
