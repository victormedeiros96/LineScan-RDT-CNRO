"""Testes de validação das combinações tipo/severidade do ICP (RDT1-52)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.services.icp_catalogo import (
    TIPOS_AUTO,
    TIPOS_CLASSE,
    TIPOS_REGISTRO,
    TIPOS_SEM_SEVERIDADE,
    carregar_catalogo,
    resolver_classe,
    resolver_defeito,
    validar_combinacao,
)


@pytest.mark.parametrize(
    "tipo, severidade",
    [
        (1, "B"),
        (1, "M"),
        (1, "A"),
        (5, "A"),
        (16, "M"),
        (18, "B"),
        (19, "A"),
        (2, None),
        (7, None),
        (10, None),
        (10, "U"),
        (15, ""),
        (20, None),
    ],
)
def test_combinacoes_validas(tipo: int, severidade: str | None) -> None:
    assert validar_combinacao(tipo, severidade) == (
        tipo,
        None if severidade in (None, "", "U") else str(severidade).upper(),
    )


@pytest.mark.parametrize(
    "tipo, severidade",
    [
        (1, None),
        (1, "U"),
        (1, ""),
        (2, "A"),
        (7, "B"),
        (10, "M"),
        (11, "A"),
        (15, "B"),
        (20, "B"),
        (0, None),
        (21, None),
    ],
)
def test_combinacoes_invalidas(tipo: int, severidade: str | None) -> None:
    with pytest.raises(ValueError):
        validar_combinacao(tipo, severidade)


def test_grupos_cobrem_os_tipos_do_catalogo() -> None:
    grupos = TIPOS_AUTO | TIPOS_CLASSE | TIPOS_SEM_SEVERIDADE | TIPOS_REGISTRO
    assert grupos == set(range(1, 21))
    assert not (TIPOS_AUTO & TIPOS_CLASSE)


def test_catalogo_so_aceita_combinacoes_validas() -> None:
    for classe, (tipo, sev) in carregar_catalogo().items():
        assert validar_combinacao(tipo, sev) == (tipo, sev), classe


def test_classe_combinada_e_resolvida_mas_variante_invalida_nao_existe() -> None:
    assert resolver_classe("T16-M") == (16, "M")
    with pytest.raises(ValueError):
        resolver_classe("T11-A")
    with pytest.raises(ValueError):
        resolver_classe("T20-B")


def test_catalogo_com_severidade_em_tipo_sem_severidade_falha(
    tmp_path: Path,
) -> None:
    caminho = tmp_path / "config.json"
    caminho.write_text(
        json.dumps({"catalogo": {"T11-A": {"tipo": 11, "severidade": "A"}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="não tem severidade"):
        carregar_catalogo(caminho)


def test_catalogo_sem_todos_os_tipos_falha(tmp_path: Path) -> None:
    caminho = tmp_path / "config.json"
    caminho.write_text(
        json.dumps({"catalogo": {"T2": {"tipo": 2, "severidade": None}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="sem os tipos"):
        carregar_catalogo(caminho)


def test_resolver_defeito_aceita_classe_ou_par_separado() -> None:
    assert resolver_defeito(classe="T16-M") == (16, "M")
    assert resolver_defeito(tipo="16", severidade="m") == (16, "M")
    assert resolver_defeito(tipo=2, severidade="A") == (2, "A")
    assert resolver_defeito(classe="T10") == (10, "U")
    assert resolver_defeito(classe="T20") == (20, None)


def test_resolver_defeito_usa_severidade_separada_no_tipo_auto() -> None:
    assert resolver_defeito(classe="T2", severidade="A") == (2, "A")
    assert resolver_defeito(classe="T2") == (2, None)


def test_resolver_defeito_rejeita_classe_divergente_do_tipo() -> None:
    with pytest.raises(ValueError, match="diverge"):
        resolver_defeito(tipo=1, classe="T16-M")
