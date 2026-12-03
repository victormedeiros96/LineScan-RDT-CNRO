"""Exportação do ICP em planilha formatada (.xlsx).

Gera um livro de apresentação a partir do laudo estruturado
(:func:`src.services.icp_laudo.montar_laudo`), sem repetir cálculo: os valores
vêm prontos do laudo. A organização é inspirada na planilha-simulador da DNIT
062/2004-PRO usada como referência no card RDT1-71:

* **Resumo** — metadados da viagem, resultado do trecho (com suficiência
  amostral), distribuição por conceito e tabela por amostra;
* **Defeitos** — uma linha por (amostra, defeito), com destaque para ICP ≤ 40;
* **Laudo** — seções (a)–(h) do item 5.5 da norma;
* **Metodologia** — fórmulas, faixas de conceito e citação da fonte.

Regra do card: apenas valores, **sem fórmulas**. Nenhum peso/fórmula/faixa de
conceito é recalculado aqui — o método continua o do
:mod:`src.services.icp_calculator` (concessionária).
"""
from __future__ import annotations

import io
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.worksheet import Worksheet

_AZUL_ESCURO = "1F4E78"
_AZUL_CLARO = "D9E1F2"
_VERMELHO_CLARO = "FFC7CE"
_VERMELHO_ESCURO = "9C0006"

_FONTE_TITULO = Font(bold=True, size=14, color="FFFFFF")
_FONTE_SECAO = Font(bold=True, size=11, color=_AZUL_ESCURO)
_FONTE_CABECALHO = Font(bold=True, color="FFFFFF")
_FONTE_ROTULO = Font(bold=True)
_FONTE_CRITICO = Font(color=_VERMELHO_ESCURO)

_PREENCHIMENTO_TITULO = PatternFill("solid", fgColor=_AZUL_ESCURO)
_PREENCHIMENTO_SECAO = PatternFill("solid", fgColor=_AZUL_CLARO)
_PREENCHIMENTO_CABECALHO = PatternFill("solid", fgColor=_AZUL_ESCURO)
_PREENCHIMENTO_CRITICO = PatternFill("solid", fgColor=_VERMELHO_CLARO)

_LADO = Side(style="thin", color="BFBFBF")
_BORDA = Border(left=_LADO, right=_LADO, top=_LADO, bottom=_LADO)

_ALINHAMENTO_CENTRO = Alignment(horizontal="center", vertical="center", wrap_text=True)
_ALINHAMENTO_ESQUERDA = Alignment(horizontal="left", vertical="top", wrap_text=True)


def _texto(valor: Any) -> Any:
    """Converte listas em texto legível; mantém números/nulos."""
    if isinstance(valor, (list, tuple)):
        return ", ".join(str(item) for item in valor)
    return valor


def _titulo(ws: Worksheet, linha: int, texto: str, ncols: int) -> int:
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=ncols)
    celula = ws.cell(row=linha, column=1, value=texto)
    celula.font = _FONTE_TITULO
    celula.fill = _PREENCHIMENTO_TITULO
    celula.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[linha].height = 24
    return linha + 1


def _secao(ws: Worksheet, linha: int, texto: str, ncols: int) -> int:
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=ncols)
    celula = ws.cell(row=linha, column=1, value=texto)
    celula.font = _FONTE_SECAO
    celula.fill = _PREENCHIMENTO_SECAO
    celula.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[linha].height = 18
    return linha + 2


def _rotulo_valor(ws: Worksheet, linha: int, pares: Iterable[tuple[Any, Any]]) -> int:
    for rotulo, valor in pares:
        ws.cell(row=linha, column=1, value=_texto(rotulo)).font = _FONTE_ROTULO
        celula = ws.cell(row=linha, column=2, value=_texto(valor))
        celula.alignment = _ALINHAMENTO_ESQUERDA
        linha += 1
    return linha + 1


def _tabela(
    ws: Worksheet,
    linha: int,
    cabecalho: Sequence[str],
    linhas: Sequence[Sequence[Any]],
    *,
    criticas: Sequence[int] = (),
    congelar: bool = False,
) -> int:
    for coluna, titulo in enumerate(cabecalho, start=1):
        celula = ws.cell(row=linha, column=coluna, value=titulo)
        celula.font = _FONTE_CABECALHO
        celula.fill = _PREENCHIMENTO_CABECALHO
        celula.alignment = _ALINHAMENTO_CENTRO
        celula.border = _BORDA
    ws.row_dimensions[linha].height = 20
    if congelar:
        ws.freeze_panes = ws.cell(row=linha + 1, column=1)
    linha += 1
    if not linhas:
        celula = ws.cell(row=linha, column=1, value="— sem registros —")
        celula.font = Font(italic=True, color="808080")
        return linha + 2

    indice_critico = set(criticas)
    for indice, valores in enumerate(linhas):
        critico = indice in indice_critico
        for coluna, valor in enumerate(valores, start=1):
            celula = ws.cell(row=linha, column=coluna, value=_texto(valor))
            celula.border = _BORDA
            celula.alignment = _ALINHAMENTO_ESQUERDA
            if isinstance(valor, float):
                celula.number_format = "0.00"
            if critico:
                celula.fill = _PREENCHIMENTO_CRITICO
                celula.font = _FONTE_CRITICO
        linha += 1
    return linha + 1


def _ajustar_larguras(ws: Worksheet, minimo: int = 10, maximo: int = 46) -> None:
    for coluna_celulas in ws.columns:
        largura = 0
        for celula in coluna_celulas:
            if celula.value is None:
                continue
            largura = max(largura, len(str(celula.value)))
        letra = get_column_letter(coluna_celulas[0].column)
        ws.column_dimensions[letra].width = max(minimo, min(maximo, largura + 2))


def _aba_resumo(ws: Worksheet, laudo: Mapping[str, Any], viagem: str) -> None:
    ncols = 13
    meta = laudo.get("metadados") or {}
    trecho = laudo.get("resumo_trecho") or {}
    amostras = laudo.get("amostras") or []

    km_inicio = meta.get("km_inicio")
    km_fim = meta.get("km_fim")
    linha = _titulo(ws, 1, f"LAUDO ICP — {laudo.get('norma', '')}", ncols)
    linha += 1
    linha = _rotulo_valor(
        ws,
        linha,
        [
            ("Viagem", viagem),
            ("Rodovia", meta.get("rodovia")),
            (
                "Trecho (km)",
                f"{km_inicio} a {km_fim}"
                if km_inicio is not None or km_fim is not None
                else None,
            ),
            ("Faixas", meta.get("faixas")),
            ("Datas", meta.get("datas")),
            ("Operadores", meta.get("operadores")),
            ("Norma", meta.get("norma") or laudo.get("norma")),
            ("Gerado em", laudo.get("gerado_em")),
        ],
    )

    inspecionadas = laudo.get("total_amostras")
    n_minimo = trecho.get("n_minimo")
    if n_minimo is not None and inspecionadas is not None:
        if float(inspecionadas) >= float(n_minimo):
            suficiencia = "Sim"
        else:
            faltam = float(n_minimo) - float(inspecionadas)
            suficiencia = f"Não — inspecionar mais {faltam:g} amostra(s)"
    else:
        suficiencia = None

    linha = _secao(ws, linha, "RESULTADO DO TRECHO", ncols)
    linha = _rotulo_valor(
        ws,
        linha,
        [
            ("ICP do trecho", trecho.get("icp", trecho.get("valor"))),
            ("Conceito", trecho.get("conceito")),
            ("Método", trecho.get("metodo")),
            ("N (amostras do trecho)", trecho.get("N")),
            ("Amostras inspecionadas", inspecionadas),
            ("Desvio padrão (S)", trecho.get("desvio_padrao")),
            ("Erro admitido (e)", trecho.get("e")),
            ("N mínimo (n)", n_minimo),
            ("Amostragem suficiente?", suficiencia),
        ],
    )

    linha = _secao(ws, linha, "DISTRIBUIÇÃO POR CONCEITO", ncols)
    distribuicao = laudo.get("distribuicao_conceitos") or []
    linha = _tabela(
        ws,
        linha,
        ["CONCEITO", "QUANTIDADE", "PERCENTUAL (%)", "ICP MÍNIMO", "ICP MÁXIMO"],
        [
            [
                item.get("conceito"),
                item.get("quantidade"),
                item.get("percentual"),
                item.get("icp_min"),
                item.get("icp_max"),
            ]
            for item in distribuicao
        ],
    )

    linha = _secao(ws, linha, "RESUMO POR AMOSTRA", ncols)
    criticas = [i for i, item in enumerate(amostras) if item.get("critico")]
    _tabela(
        ws,
        linha,
        [
            "AMOSTRA",
            "RODOVIA",
            "KM INICIAL",
            "KM FINAL",
            "FAIXA",
            "PLACAS",
            "VDT",
            "q",
            "VDC",
            "ICP",
            "CONCEITO",
            "EM BRANCO",
            "ICP ≤ 40",
        ],
        [
            [
                item.get("amostra"),
                item.get("rodovia"),
                item.get("km_inicial"),
                item.get("km_final"),
                item.get("faixa"),
                item.get("total_placas"),
                item.get("vdt"),
                item.get("q"),
                item.get("vdc"),
                item.get("icp"),
                item.get("conceito"),
                "sim" if item.get("em_branco") else "não",
                "sim" if item.get("critico") else "não",
            ]
            for item in amostras
        ],
        criticas=criticas,
    )
    _ajustar_larguras(ws)


def _aba_defeitos(ws: Worksheet, laudo: Mapping[str, Any]) -> None:
    defeitos = laudo.get("defeitos") or []
    linha = _titulo(ws, 1, "DEFEITOS — UMA LINHA POR (AMOSTRA, DEFEITO)", 11)
    linha += 1
    criticas = [i for i, item in enumerate(defeitos) if item.get("critico")]
    _tabela(
        ws,
        linha,
        [
            "AMOSTRA",
            "KM INICIAL",
            "KM FINAL",
            "FAIXA",
            "TIPO",
            "DEFEITO",
            "SEVERIDADE",
            "PLACAS AFETADAS",
            "DENSIDADE (%)",
            "VD",
            "ICP ≤ 40",
        ],
        [
            [
                item.get("amostra"),
                item.get("km_inicial"),
                item.get("km_final"),
                item.get("faixa"),
                item.get("tipo"),
                item.get("nome"),
                item.get("severidade"),
                item.get("placas_afetadas"),
                item.get("densidade"),
                item.get("vd"),
                "sim" if item.get("critico") else "não",
            ]
            for item in defeitos
        ],
        criticas=criticas,
        congelar=True,
    )
    _ajustar_larguras(ws)


def _texto_paragrafo(ws: Worksheet, linha: int, titulo: str, texto: Any, ncols: int) -> int:
    ws.cell(row=linha, column=1, value=titulo).font = _FONTE_ROTULO
    linha += 1
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=ncols)
    celula = ws.cell(row=linha, column=1, value=texto)
    celula.alignment = _ALINHAMENTO_ESQUERDA
    ws.row_dimensions[linha].height = 30
    return linha + 2


def _tabela_secao(
    ws: Worksheet,
    linha: int,
    titulo: str,
    cabecalho: Sequence[str],
    linhas: Sequence[Sequence[Any]],
    ncols: int,
) -> int:
    ws.cell(row=linha, column=1, value=titulo).font = _FONTE_ROTULO
    linha += 1
    return _tabela(ws, linha, cabecalho, linhas)


def _aba_laudo(ws: Worksheet, laudo: Mapping[str, Any]) -> None:
    ncols = 8
    meta = laudo.get("metadados") or {}
    trecho = laudo.get("resumo_trecho") or {}
    secoes = laudo.get("secoes") or {}
    defeitos = laudo.get("defeitos") or []

    linha = _titulo(ws, 1, f"LAUDO — {laudo.get('norma', '')} (item 5.5)", ncols)
    linha += 1
    condicao = (
        f"Rodovia {meta.get('rodovia') or '—'}, trecho "
        f"{meta.get('km_inicio')} a {meta.get('km_fim')} km; "
        f"{laudo.get('total_amostras')} amostras avaliadas; "
        f"ICP do trecho = {trecho.get('icp', trecho.get('valor'))}; "
        f"conceito {trecho.get('conceito') or '—'}."
    )
    linha = _texto_paragrafo(
        ws,
        linha,
        "a) Condição geral da estrutura e comportamento",
        condicao,
        ncols,
    )
    linha = _texto_paragrafo(
        ws,
        linha,
        "b) Conceito atribuído",
        f"ICP do trecho = {trecho.get('icp', trecho.get('valor'))} "
        f"({trecho.get('conceito') or '—'}).",
        ncols,
    )

    linha = _texto_paragrafo(
        ws,
        linha,
        "c) Juntas, selante, defeitos atípicos, desgaste, assentamentos e buracos",
        None,
        ncols,
    )
    juntas = (secoes.get("juntas_selante") or {}).get("itens") or []
    linha = _tabela_secao(
        ws,
        linha,
        "Juntas e selante (defeito 5)",
        [
            "AMOSTRA",
            "KM INICIAL",
            "FAIXA",
            "SEVERIDADE",
            "JUNTAS AFETADAS",
            "DENSIDADE (%)",
            "EXTENSÃO (m)",
            "VD",
        ],
        [
            [
                item.get("amostra"),
                item.get("km_inicial"),
                item.get("faixa"),
                item.get("severidade"),
                item.get("juntas_afetadas"),
                item.get("densidade"),
                item.get("extensao_m"),
                item.get("vd"),
            ]
            for item in juntas
        ],
        ncols,
    )

    atipicos = (secoes.get("defeitos_atipicos") or {}).get("itens") or []
    linha = _tabela_secao(
        ws,
        linha,
        "Defeitos atípicos",
        ["AMOSTRA", "KM INICIAL", "FAIXA", "TIPO", "DESCRIÇÃO", "SEVERIDADE"],
        [
            [
                item.get("amostra"),
                item.get("km_inicial"),
                item.get("faixa"),
                item.get("tipo"),
                item.get("nome"),
                item.get("severidade"),
            ]
            for item in atipicos
        ],
        ncols,
    )

    desgaste = [item for item in defeitos if int(item.get("tipo") or 0) == 10]
    linha = _tabela_secao(
        ws,
        linha,
        "Desgaste superficial (defeito 10)",
        ["AMOSTRA", "KM INICIAL", "FAIXA", "DENSIDADE (%)", "PLACAS AFETADAS", "VD"],
        [
            [
                item.get("amostra"),
                item.get("km_inicial"),
                item.get("faixa"),
                item.get("densidade"),
                item.get("placas_afetadas"),
                item.get("vd"),
            ]
            for item in desgaste
        ],
        ncols,
    )

    for chave, titulo in (
        ("assentamentos", "Assentamentos"),
        ("buracos", "Buracos"),
    ):
        itens = (secoes.get(chave) or {}).get("itens") or []
        linha = _tabela_secao(
            ws,
            linha,
            titulo,
            ["AMOSTRA", "KM INICIAL", "FAIXA", "TIPO", "DESCRIÇÃO", "SEVERIDADE"],
            [
                [
                    item.get("amostra"),
                    item.get("km_inicial"),
                    item.get("faixa"),
                    item.get("tipo"),
                    item.get("nome"),
                    item.get("severidade"),
                ]
                for item in itens
            ],
            ncols,
        )

    linha = _texto_paragrafo(
        ws,
        linha,
        "d) Sugestão de alteração do conceito, se houver",
        None,
        ncols,
    )
    linha = _texto_paragrafo(
        ws,
        linha,
        "e) Prováveis causas dos defeitos",
        None,
        ncols,
    )

    criticas = laudo.get("amostras_criticas") or []
    linha = _tabela_secao(
        ws,
        linha,
        "f) Amostras com ICP ≤ 40",
        ["AMOSTRA", "KM INICIAL", "FAIXA", "ICP", "CONCEITO"],
        [
            [
                item.get("amostra"),
                item.get("km_inicial"),
                item.get("faixa"),
                item.get("icp"),
                item.get("conceito"),
            ]
            for item in criticas
        ],
        ncols,
    )
    linha = _texto_paragrafo(
        ws,
        linha,
        "g) Fichas de inspeção anexas",
        "Anexar a ficha de inspeção de cada amostra.",
        ncols,
    )
    ws.cell(
        row=linha,
        column=1,
        value="h) Assinatura do avaliador e data",
    ).font = _FONTE_ROTULO
    linha += 2
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=ncols)
    ws.cell(
        row=linha,
        column=1,
        value="________________________________________     ____ / ____ / ________",
    )
    _ajustar_larguras(ws)


def _aba_metodologia(ws: Worksheet, laudo: Mapping[str, Any]) -> None:
    ncols = 2
    linha = _titulo(ws, 1, "METODOLOGIA E FONTES", ncols)
    linha += 1
    itens = [
        ("Norma", laudo.get("norma")),
        (
            "Método",
            "Avaliação objetiva pelo método CERL, conforme implementação da "
            "concessionária (planilhas ICP Pedágio / Anexo II).",
        ),
        (
            "Valor dedutível (VD)",
            "Valor da curva do defeito (DNIT 062, itens 6.1–6.18) na densidade "
            "de placas afetadas. O defeito 5 (selagem) usa valor fixo: "
            "B=2, M=4, A=8.",
        ),
        ("VDT", "Soma dos valores dedutíveis da amostra."),
        (
            "q",
            "Número de tipos de defeito (exceto a selagem) cujo maior VD é "
            "maior ou igual a 5.",
        ),
        (
            "VDC",
            "Maior valor entre a maior correção 'q1 por defeito' e a curva q "
            "do gráfico do VDT.",
        ),
        ("ICP (amostra)", "ICP = 100 − VDC."),
        (
            "ICP (trecho)",
            "Inspeção total: média aritmética. Amostragem com adicionais: "
            "ICPt = ((N−A)/N)·ICP1 + (A/N)·ICP2.",
        ),
        (
            "N mínimo (n)",
            "n = max(5, teto(N·S² / ((e²/4)·(N−1) + S²))) — "
            "DNIT 062/2004-PRO, item 6.",
        ),
        (
            "Faixas de conceito (Anexo B)",
            "Destruído <10; Muito Ruim 10–25; Ruim 25–40; Razoável 40–55; "
            "Bom 55–70; Muito Bom 70–85; Excelente 85–100.",
        ),
    ]
    for rotulo, texto in itens:
        ws.cell(row=linha, column=1, value=rotulo).font = _FONTE_ROTULO
        ws.cell(row=linha, column=1).alignment = _ALINHAMENTO_ESQUERDA
        celula = ws.cell(row=linha, column=2, value=texto)
        celula.alignment = _ALINHAMENTO_ESQUERDA
        ws.row_dimensions[linha].height = 32
        linha += 1
    _ajustar_larguras(ws)
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 90


def gerar_xlsx(laudo: Mapping[str, Any], *, viagem: str = "") -> bytes:
    """Monta o livro .xlsx do laudo e devolve os bytes (somente valores)."""
    wb = Workbook()
    wb.remove(wb.active)

    resumo = wb.create_sheet("Resumo")
    _aba_resumo(resumo, laudo, viagem)

    defeitos = wb.create_sheet("Defeitos")
    _aba_defeitos(defeitos, laudo)

    laudo_ws = wb.create_sheet("Laudo")
    _aba_laudo(laudo_ws, laudo)

    metodologia = wb.create_sheet("Metodologia")
    _aba_metodologia(metodologia, laudo)

    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        if ws.sheet_properties.pageSetUpPr is None:
            ws.sheet_properties.pageSetUpPr = PageSetupProperties()
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
