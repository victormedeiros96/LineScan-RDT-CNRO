"""Testes dos endpoints de ICP (RDT1-17)."""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from icp_xlsx_builder import montar_workbook

from src.api.routes_reports import router
from src.core.config import Settings
from src.core.dependencies import get_settings_dep
from src.services import resultado_store


def _cliente(dados_dir: Path) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_settings_dep] = lambda: Settings(dados_dir=dados_dir)
    return TestClient(app)


@pytest.fixture()
def viagem(tmp_path: Path) -> Path:
    base = tmp_path / "dados" / "Viagem ICP"
    base.mkdir(parents=True, exist_ok=True)
    return tmp_path / "dados"


def test_importa_ficha_e_devolve_icps(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[dict] = []
    monkeypatch.setattr(
        resultado_store,
        "persistir_resultados",
        lambda **kwargs: chamadas.append(kwargs) or len(kwargs["resultados"]),
    )
    conteudo = montar_workbook(
        [
            {
                "amostra": "ICP_1",
                "total_placas": 12,
                "defeitos": [[5, "B", 33.3333333333], [10, "U", 100.0]],
            }
        ]
    )

    resposta = _cliente(viagem).post(
        "/api/relatorios/icp/Viagem ICP",
        files={
            "file": (
                "ficha.xlsx",
                conteudo,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total_amostras"] == 1
    assert corpo["persistidos"] == 1
    assert corpo["resultados"][0]["icp"] == pytest.approx(86.468221664025, abs=1e-6)
    assert corpo["resultados"][0]["km"] == 33
    assert chamadas[0]["tipo_analise"] == "icp"
    assert chamadas[0]["norma"] == resultado_store.NORMA_ICP


def test_get_icp_filtra_por_km(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    itens = [
        {"km": 33, "amostra": "ICP_1", "tipo_analise": "icp", "valor": 84.11},
        {"km": 214, "amostra": "ICP_1", "tipo_analise": "icp", "valor": 70.0},
    ]
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: itens
    )

    cliente = _cliente(viagem)
    todos = cliente.get("/api/relatorios/icp/Viagem ICP")
    filtrados = cliente.get("/api/relatorios/icp/Viagem ICP", params={"km": 214})

    assert todos.status_code == 200
    assert len(todos.json()) == 2
    assert [item["km"] for item in filtrados.json()] == [214]


def test_viagem_desconhecida_retorna_404(tmp_path: Path) -> None:
    resposta = _cliente(tmp_path).post(
        "/api/relatorios/icp/Inexistente",
        files={"file": ("ficha.xlsx", b"x", "application/octet-stream")},
    )
    assert resposta.status_code == 404


def test_arquivo_invalido_retorna_400(viagem: Path) -> None:
    resposta = _cliente(viagem).post(
        "/api/relatorios/icp/Viagem ICP",
        files={"file": ("ficha.txt", b"x", "text/plain")},
    )
    assert resposta.status_code == 400


def test_exporta_laudo_icp_em_csv(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    itens = [
        {
            "km": 33,
            "amostra": "ICP_1",
            "tipo_analise": "icp",
            "valor": 84.11,
            "conceito": "Muito Bom",
            "rodovia": "BR-364",
            "km_inicial": 33.6,
            "km_final": 33.7,
            "faixa": "2",
            "total_placas": 20,
            "vdt": 20.0,
            "q": 1,
            "vdc": 15.89,
            "defeitos": [
                {"tipo": 5, "severidade": "B", "densidade": 33.33, "placas_afetadas": 7, "vd": 2.0},
                {"tipo": 10, "severidade": "U", "densidade": 100.0, "placas_afetadas": 20, "vd": 18.0},
            ],
        }
    ]
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: itens
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/exportar")

    assert resposta.status_code == 200
    assert "text/csv" in resposta.headers["content-type"]
    assert "icp_Viagem ICP.csv" in resposta.headers["content-disposition"]
    linhas = resposta.text.strip().splitlines()
    assert linhas[0].startswith("AMOSTRA,RODOVIA,KM_INICIAL")
    assert len(linhas) == 3
    assert "ICP_1,BR-364" in linhas[1]
    assert "Defeito na selagem das juntas" in linhas[1]
    assert "Desgaste superficial" in linhas[2]


def test_exporta_laudo_sem_resultados_retorna_404(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: []
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/exportar")

    assert resposta.status_code == 404


def test_calcula_e_persiste_icp_do_trecho(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    itens = [
        {"km": 33, "amostra": "ICP_1", "tipo_analise": "icp", "icp": 80.0},
        {"km": 33, "amostra": "ICP_2", "tipo_analise": "icp", "icp": 60.0},
        {"km": 34, "amostra": "ICP_3", "tipo_analise": "icp", "icp": 40.0},
    ]
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: itens
    )
    salvo: list[dict] = []
    monkeypatch.setattr(
        resultado_store,
        "persistir_resultados",
        lambda **kwargs: salvo.append(kwargs) or 1,
    )

    resposta = _cliente(viagem).post(
        "/api/relatorios/icp/Viagem ICP/trecho",
        json={"metodo": "total", "e": 5},
    )

    assert resposta.status_code == 200
    trecho = resposta.json()["trecho"]
    assert trecho["icp"] == pytest.approx(60.0)
    assert trecho["conceito"] == "Bom"
    assert trecho["N"] == 3
    assert trecho["n_minimo"] == 3
    assert len(salvo) == 1
    assert salvo[0]["tipo_analise"] == "icp"
    persistido = salvo[0]["resultados"][0]
    assert persistido["km"] == 0
    assert persistido["nivel"] == "trecho"
    assert persistido["icp"] == pytest.approx(60.0)


def test_trecho_com_e_invalido_retorna_400(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    itens = [{"km": 33, "amostra": "ICP_1", "tipo_analise": "icp", "icp": 80.0}]
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: itens
    )

    resposta = _cliente(viagem).post(
        "/api/relatorios/icp/Viagem ICP/trecho", json={"e": 0}
    )

    assert resposta.status_code == 400


def test_trecho_sem_amostras_retorna_404(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: []
    )

    resposta = _cliente(viagem).post(
        "/api/relatorios/icp/Viagem ICP/trecho", json={}
    )

    assert resposta.status_code == 404


def test_get_trecho_persistido_e_separa_das_amostras(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trecho = {
        "km": 0,
        "amostra": None,
        "tipo_analise": "icp",
        "nivel": "trecho",
        "valor": 64.0,
        "icp": 64.0,
        "conceito": "Bom",
        "N": 10,
        "n_minimo": 6,
    }
    amostra = {
        "km": 33,
        "amostra": "ICP_1",
        "tipo_analise": "icp",
        "valor": 80.0,
    }
    monkeypatch.setattr(
        resultado_store,
        "carregar_resultados",
        lambda *_args, **_kwargs: [trecho, amostra],
    )

    cliente = _cliente(viagem)
    consulta = cliente.get("/api/relatorios/icp/Viagem ICP/trecho")
    amostras = cliente.get("/api/relatorios/icp/Viagem ICP")

    assert consulta.status_code == 200
    assert consulta.json()["icp"] == 64.0
    assert consulta.json()["n_minimo"] == 6
    assert amostras.status_code == 200
    assert [item["amostra"] for item in amostras.json()] == ["ICP_1"]


def test_get_trecho_inexistente_retorna_404(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: []
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/trecho")
    assert resposta.status_code == 404


def test_exporta_trecho_no_csv(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    itens = [
        {
            "km": 33,
            "amostra": "ICP_1",
            "tipo_analise": "icp",
            "valor": 80.0,
            "conceito": "Muito Bom",
            "defeitos": [],
        },
        {
            "km": 0,
            "amostra": None,
            "tipo_analise": "icp",
            "nivel": "trecho",
            "valor": 64.0,
            "icp": 64.0,
            "conceito": "Bom",
            "N": 10,
            "n_minimo": 6,
            "desvio_padrao": 12.5,
            "e": 5.0,
            "metodo": "amostragem_adicional",
        },
    ]
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: itens
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/exportar")

    assert resposta.status_code == 200
    linhas = resposta.text.strip().splitlines()
    assert "N_MINIMO" in linhas[0]
    assert "METODO" in linhas[0]
    assert "TRECHO" in linhas[-1]
    assert "amostragem_adicional" in linhas[-1]


def _resultados_laudo() -> list[dict]:
    return [
        {
            "km": 33,
            "amostra": "ICP_1",
            "tipo_analise": "icp",
            "icp": 84.0,
            "conceito": "Muito Bom",
            "rodovia": "BR-364",
            "km_inicial": 33.6,
            "km_final": 33.62,
            "faixa": "2",
            "data": "12/11/2026",
            "operador": "Fulano",
            "total_placas": 20,
            "vdt": 16.0,
            "q": 1,
            "vdc": 16.0,
            "defeitos": [
                {"tipo": 5, "severidade": "B", "densidade": 10.0, "placas_afetadas": 2, "vd": 2.0},
                {"tipo": 10, "severidade": "U", "densidade": 100.0, "placas_afetadas": 20, "vd": 14.0},
            ],
        },
        {
            "km": 33,
            "amostra": "ICP_2",
            "tipo_analise": "icp",
            "icp": 100.0,
            "conceito": "Excelente",
            "rodovia": "BR-364",
            "km_inicial": 33.62,
            "km_final": 33.64,
            "faixa": "2",
            "total_placas": 20,
            "vdt": 0.0,
            "q": 0,
            "vdc": 0.0,
            "defeitos": [],
        },
        {
            "km": 33,
            "amostra": "ICP_3",
            "tipo_analise": "icp",
            "icp": 38.0,
            "conceito": "Ruim",
            "rodovia": "BR-364",
            "km_inicial": 33.64,
            "km_final": 33.66,
            "faixa": "2",
            "total_placas": 20,
            "vdt": 62.0,
            "q": 1,
            "vdc": 62.0,
            "defeitos": [
                {"tipo": 7, "severidade": "A", "densidade": 100.0, "placas_afetadas": 20, "vd": 62.0},
            ],
        },
    ]


def test_get_laudo_icp_estruturado(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: _resultados_laudo()
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/laudo")

    assert resposta.status_code == 200
    laudo = resposta.json()
    assert laudo["norma"] == "DNIT 062/2004-PRO"
    assert laudo["metadados"]["rodovia"] == "BR-364"
    assert laudo["total_amostras"] == 3
    assert laudo["amostras_em_branco"] == ["ICP_2"]
    assert [item["amostra"] for item in laudo["amostras_criticas"]] == ["ICP_3"]
    assert len(laudo["secoes"]["juntas_selante"]["itens"]) == 1
    assert laudo["secoes"]["juntas_selante"]["itens"][0]["amostra"] == "ICP_1"
    assert laudo["secoes"]["juntas_selante"]["resumo"]["amostras_afetadas"] == 1
    conceitos = {item["conceito"] for item in laudo["distribuicao_conceitos"]}
    assert conceitos == {"Muito Bom", "Excelente", "Ruim"}


def test_exporta_laudo_csv_com_secoes(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: _resultados_laudo()
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/laudo.csv")

    assert resposta.status_code == 200
    assert "text/csv" in resposta.headers["content-type"]
    assert "laudo_icp_Viagem ICP.csv" in resposta.headers["content-disposition"]
    texto = resposta.text
    assert "LAUDO ICP — DNIT 062/2004-PRO" in texto
    assert "RESUMO POR AMOSTRA" in texto
    assert "DEFEITOS (UMA LINHA POR DEFEITO)" in texto
    assert "JUNTAS E SELANTE (DEFEITO 5)" in texto
    assert "DEFEITOS ATÍPICOS" in texto
    assert "ASSENTAMENTOS" in texto
    assert "BURACOS" in texto
    assert "AMOSTRAS COM ICP <= 40" in texto
    assert "DISTRIBUIÇÃO POR CONCEITO" in texto
    assert "Defeito na selagem das juntas" in texto
    # Amostra em branco entra no resumo, mas não na tabela de defeitos.
    assert "ICP_2" in texto
    assert "ICP_2,33.62" not in texto.split("DEFEITOS (UMA LINHA POR DEFEITO)")[1].split("JUNTAS E SELANTE")[0]


def test_exporta_laudo_pdf(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: _resultados_laudo()
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/laudo.pdf")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "application/pdf"
    assert "laudo_icp_Viagem ICP.pdf" in resposta.headers["content-disposition"]
    assert resposta.content.startswith(b"%PDF")
    assert resposta.content.count(b"/Type /Page") >= 1


def test_exporta_laudo_pdf_sem_resultados_retorna_404(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resultado_store, "carregar_resultados", lambda *_args, **_kwargs: [])

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/laudo.pdf")

    assert resposta.status_code == 404


def test_exporta_icp_em_xlsx_formatado(viagem: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: _resultados_laudo()
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/exportar.xlsx")

    assert resposta.status_code == 200
    assert "spreadsheetml" in resposta.headers["content-type"]
    assert "icp_Viagem ICP.xlsx" in resposta.headers["content-disposition"]

    wb = openpyxl.load_workbook(io.BytesIO(resposta.content), data_only=False)
    assert set(wb.sheetnames) == {"Resumo", "Defeitos", "Laudo", "Metodologia"}

    # Regra do card: somente valores, nenhuma fórmula.
    for ws in wb.worksheets:
        for linha in ws.iter_rows():
            for celula in linha:
                assert not (isinstance(celula.value, str) and celula.value.startswith("="))

    resumo = [c.value for row in wb["Resumo"].iter_rows() for c in row if c.value is not None]
    assert "BR-364" in resumo
    assert "ICP_3" in resumo
    assert "Ruim" in resumo

    # Defeitos: uma linha por defeito; amostra em branco não aparece.
    defeitos = wb["Defeitos"]
    nao_dados = {
        None,
        "AMOSTRA",
        "DEFEITOS — UMA LINHA POR (AMOSTRA, DEFEITO)",
    }
    amostras_defeitos = [
        celula.value for celula in defeitos["A"] if celula.value not in nao_dados
    ]
    assert "ICP_1" in amostras_defeitos
    assert "ICP_3" in amostras_defeitos
    assert "ICP_2" not in amostras_defeitos

    # Amostra crítica (ICP ≤ 40) destacada em vermelho.
    linha_critica = next(
        row for row in defeitos.iter_rows() if row[0].value == "ICP_3"
    )
    assert any(
        celula.fill
        and celula.fill.fgColor
        and "FFC7CE" in str(celula.fill.fgColor.rgb)
        for celula in linha_critica
    )

    laudo = [c.value for row in wb["Laudo"].iter_rows() for c in row if c.value is not None]
    assert any("f) Amostras com ICP" in str(valor) for valor in laudo)
    metodologia = [
        c.value for row in wb["Metodologia"].iter_rows() for c in row if c.value is not None
    ]
    assert any("VDC" in str(valor) for valor in metodologia)


def test_exporta_xlsx_sem_resultados_retorna_404(
    viagem: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        resultado_store, "carregar_resultados", lambda *_args, **_kwargs: []
    )

    resposta = _cliente(viagem).get("/api/relatorios/icp/Viagem ICP/exportar.xlsx")

    assert resposta.status_code == 404
