"""Testes do laudo do ICP em PDF — RDT1-78.

O PDF deve ser, no mínimo, tão completo quanto as planilhas: todas as amostras
(inclusive em branco), total de placas, todos os defeitos (não só o desgaste) e
a consolidação por km. Aqui interceptamos as tabelas geradas para conferir as
linhas sem depender de extração de texto do binário.
"""

from __future__ import annotations

from src.services import icp_laudo_pdf
from src.services.icp_laudo import LIMITE_ICP_CRITICO, montar_laudo


def _amostra(amostra: str, icp: float, *, km: float, defeitos=None, **extras) -> dict:
    return {
        "amostra": amostra,
        "tipo_analise": "icp",
        "km": int(km),
        "km_inicial": km,
        "km_final": km + 0.02,
        "rodovia": "BR-364",
        "faixa": "2",
        "total_placas": 20,
        "vdt": sum(float(d.get("vd") or 0) for d in (defeitos or [])),
        "q": 1,
        "vdc": 100.0 - icp,
        "icp": icp,
        "conceito": "Excelente" if icp >= 90 else ("Bom" if icp >= 55 else "Ruim"),
        "defeitos": defeitos or [],
        **extras,
    }


def _capturar_tabelas(monkeypatch) -> list[tuple[list, list[list]]]:
    chamadas: list[tuple[list, list[list]]] = []
    original = icp_laudo_pdf._tabela

    def espiao(cabecalho, linhas, **kwargs):
        chamadas.append((list(cabecalho), [list(linha) for linha in linhas]))
        return original(cabecalho, linhas, **kwargs)

    monkeypatch.setattr(icp_laudo_pdf, "_tabela", espiao)
    return chamadas


def _tabela_por_cabecalho(chamadas, *rotulos: str):
    for cabecalho, linhas in chamadas:
        if all(rotulo in cabecalho for rotulo in rotulos):
            return cabecalho, linhas
    raise AssertionError(f"Nenhuma tabela com cabeçalho contendo {rotulos}")


def test_pdf_e_minimo_tao_completo_quanto_as_planilhas(monkeypatch) -> None:
    itens = [
        _amostra("A001", 100.0, km=33.60),
        _amostra(
            "A002",
            84.0,
            km=33.62,
            defeitos=[
                {"tipo": 5, "severidade": "B", "densidade": 10.0, "placas_afetadas": 2, "vd": 2.0},
                {"tipo": 10, "severidade": "U", "densidade": 100.0, "placas_afetadas": 20, "vd": 14.0},
            ],
        ),
        _amostra(
            "A003",
            LIMITE_ICP_CRITICO,
            km=34.10,
            defeitos=[
                {"tipo": 7, "severidade": "A", "densidade": 40.0, "placas_afetadas": 8, "vd": 12.0},
            ],
        ),
    ]
    laudo = montar_laudo(itens)

    chamadas = _capturar_tabelas(monkeypatch)
    pdf = icp_laudo_pdf.gerar_pdf(laudo, viagem="Viagem X")

    assert pdf.startswith(b"%PDF")

    # Resumo do trecho traz o total de placas (geral).
    _, linhas_resumo = _tabela_por_cabecalho(chamadas, "Campo", "Valor")
    rotulos = [linha[0] for linha in linhas_resumo]
    assert "Total de placas" in rotulos
    linha_placas = next(linha for linha in linhas_resumo if linha[0] == "Total de placas")
    assert linha_placas[1] == "60"  # 3 amostras x 20 placas

    # Resumo por amostra lista TODAS as amostras, inclusive a em branco.
    cab_amostra, linhas_amostra = _tabela_por_cabecalho(chamadas, "Amostra", "Placas")
    col_amostra = cab_amostra.index("Amostra")
    assert {linha[col_amostra] for linha in linhas_amostra} == {"A001", "A002", "A003"}
    col_placas = cab_amostra.index("Placas")
    assert all(linha[col_placas] == 20 for linha in linhas_amostra)

    # Todos os defeitos aparecem (não só o desgaste): tipos 5, 10 e 7.
    cab_def, linhas_def = _tabela_por_cabecalho(chamadas, "Defeito", "Tipo")
    col_tipo = cab_def.index("Tipo")
    assert [linha[col_tipo] for linha in linhas_def] == [5, 10, 7]

    # Consolidação por km: km 33 (duas amostras) e km 34 (uma).
    _, linhas_km = _tabela_por_cabecalho(chamadas, "KM", "Amostras")
    assert [(linha[0], linha[1]) for linha in linhas_km] == [(33, 2), (34, 1)]


def test_pdf_com_apenas_amostra_em_branco(monkeypatch) -> None:
    laudo = montar_laudo([_amostra("A001", 100.0, km=10.0)])

    chamadas = _capturar_tabelas(monkeypatch)
    icp_laudo_pdf.gerar_pdf(laudo, viagem="V")

    _, linhas_def = _tabela_por_cabecalho(chamadas, "Defeito", "Tipo")
    assert linhas_def == []
