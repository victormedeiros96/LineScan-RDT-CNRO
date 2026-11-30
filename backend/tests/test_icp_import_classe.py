"""Importação de ficha CSV com classe combinada do ICP (RDT1-51)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.services.icp_import import importar_icp


def _csv(tmp_path: Path, texto: str) -> Path:
    caminho = tmp_path / "ficha.csv"
    caminho.write_text(texto, encoding="utf-8")
    return caminho


def test_importa_csv_com_classe_e_severidade_separada(tmp_path: Path) -> None:
    arquivo = _csv(
        tmp_path,
        "amostra,total_placas,classe,severidade,placas_afetadas\n"
        "A1,20,T16-M,,2\n"
        "A1,20,T2,A,1\n"
        "A1,20,T10,,1\n",
    )
    resultado = importar_icp(arquivo)
    assert len(resultado) == 1
    pares = {(d["tipo"], d["severidade"]) for d in resultado[0]["defeitos"]}
    assert (16, "M") in pares
    assert (2, "A") in pares
    assert (10, "U") in pares


def test_importa_csv_no_formato_tipo_mais_severidade(tmp_path: Path) -> None:
    arquivo = _csv(
        tmp_path,
        "amostra,total_placas,tipo,severidade,placas_afetadas\n"
        "A1,20,16,M,2\n",
    )
    resultado = importar_icp(arquivo)
    pares = {(d["tipo"], d["severidade"]) for d in resultado[0]["defeitos"]}
    assert (16, "M") in pares


def test_classe_sem_severidade_em_tipo_que_exige_severidade_falha(
    tmp_path: Path,
) -> None:
    arquivo = _csv(
        tmp_path,
        "amostra,total_placas,classe,placas_afetadas\n"
        "A1,20,T2,1\n",
    )
    with pytest.raises(ValueError, match="exige severidade"):
        importar_icp(arquivo)
