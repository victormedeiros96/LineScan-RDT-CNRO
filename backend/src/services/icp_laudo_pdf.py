"""Laudo do ICP em PDF (DNIT 062/2004-PRO, item 5.5).

Recebe o laudo já montado por :func:`src.services.icp_laudo.montar_laudo` e
apenas o apresenta em formato de documento assinável. Nenhum valor, peso ou
faixa de conceito é recalculado aqui.

O layout segue as alíneas (a)–(h) do item 5.5 da norma: condição geral,
conceito, juntas/selante e demais ocorrências, sugestão de alteração de
conceito, causas prováveis, amostras com ICP ≤ 40, fichas anexas e campo de
assinatura/data.

Decisão do card RDT1-73: o botão "Exportar laudo" deixa de baixar o CSV cru e
passa a baixar este PDF; os endpoints CSV continuam disponíveis por
compatibilidade.
"""
from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

_AZUL = colors.HexColor("#1F4E78")
_AZUL_CLARO = colors.HexColor("#D9E1F2")
_VERMELHO_CLARO = colors.HexColor("#FFC7CE")
_VERMELHO_ESCURO = colors.HexColor("#9C0006")
_CINZA = colors.HexColor("#BFBFBF")

_MARGEM = 12 * mm


def _texto(valor: Any) -> str:
    """Normaliza símbolos que a fonte padrão (Helvetica/WinAnsi) não cobre."""
    if valor is None:
        return "—"
    if isinstance(valor, (list, tuple)):
        valor = ", ".join(str(item) for item in valor)
    return (
        str(valor)
        .replace("≤", "<=")
        .replace("≥", ">=")
        .replace("–", "-")
        .replace("—", "-")
        .replace("×", "x")
    )


def _num(valor: Any, casas: int = 2) -> str:
    if valor is None:
        return "—"
    try:
        return f"{float(valor):.{casas}f}"
    except (TypeError, ValueError):
        return _texto(valor)


def _data_br(valor: Any) -> str:
    """Formata o ``gerado_em`` (ISO) como dd/mm/aaaa; mantém o que já vier pronto."""
    texto = _texto(valor)
    if "T" in texto and len(texto) >= 10 and texto[4] == "-":
        ano, mes, dia = texto[:10].split("-")
        return f"{dia}/{mes}/{ano}"
    return texto


def _estilos() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "titulo": ParagraphStyle(
            "TituloLaudo",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=_AZUL,
            alignment=TA_CENTER,
            spaceAfter=2,
        ),
        "subtitulo": ParagraphStyle(
            "SubtituloLaudo",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#444444"),
            spaceAfter=8,
        ),
        "secao": ParagraphStyle(
            "SecaoLaudo",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=13,
            textColor=_AZUL,
            spaceBefore=8,
            spaceAfter=4,
        ),
        "corpo": ParagraphStyle(
            "CorpoLaudo",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            alignment=TA_JUSTIFY,
        ),
        "rotulo": ParagraphStyle(
            "RotuloLaudo",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=12,
        ),
        "celula": ParagraphStyle(
            "CelulaLaudo",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9,
        ),
        "assinatura": ParagraphStyle(
            "AssinaturaLaudo",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            alignment=TA_CENTER,
            spaceBefore=28,
        ),
    }


def _paragrafo(estilos: Mapping[str, ParagraphStyle], texto: str) -> Paragraph:
    return Paragraph(_texto(texto), estilos["corpo"])


def _tabela(
    cabecalho: Sequence[str],
    linhas: Sequence[Sequence[Any]],
    *,
    estilos: Mapping[str, ParagraphStyle],
    larguras: Sequence[float] | None = None,
    destacar: Sequence[bool] | None = None,
) -> Table:
    """Tabela com cabeçalho repetido e, opcionalmente, linhas em destaque."""
    celula = estilos["celula"]
    dados = [[Paragraph(_texto(item), celula) for item in cabecalho]]
    for linha in linhas:
        dados.append([Paragraph(_texto(item), celula) for item in linha])
    if len(dados) == 1:
        dados.append([Paragraph("— sem registros —", celula)] + [""] * (len(cabecalho) - 1))

    comando: list[tuple] = [
        ("BACKGROUND", (0, 0), (-1, 0), _AZUL),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, _CINZA),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    for indice, critico in enumerate(destacar or []):
        if not critico:
            continue
        numero_linha = indice + 1
        comando.append(("BACKGROUND", (0, numero_linha), (-1, numero_linha), _VERMELHO_CLARO))
        comando.append(("TEXTCOLOR", (0, numero_linha), (-1, numero_linha), _VERMELHO_ESCURO))

    tabela = Table(dados, colWidths=larguras, repeatRows=1)
    tabela.setStyle(TableStyle(comando))
    return tabela


def _cabecalho_rodape(canvas: Any, doc: BaseDocTemplate, viagem: str) -> None:
    canvas.saveState()
    largura, altura = landscape(A4)
    canvas.setStrokeColor(_CINZA)
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.HexColor("#666666"))
    canvas.drawString(_MARGEM, altura - 8 * mm, f"Laudo ICP - DNIT 062/2004-PRO - {_texto(viagem)}")
    canvas.drawRightString(
        largura - _MARGEM,
        8 * mm,
        f"Página {doc.page}",
    )
    canvas.line(_MARGEM, 11 * mm, largura - _MARGEM, 11 * mm)
    canvas.restoreState()


def _metadados_tabela(laudo: Mapping[str, Any], estilos: Mapping[str, ParagraphStyle]) -> Table:
    meta = laudo.get("metadados") or {}
    pares = [
        ("Rodovia", _texto(meta.get("rodovia"))),
        ("KM inicial", _num(meta.get("km_inicio"), 3)),
        ("KM final", _num(meta.get("km_fim"), 3)),
        ("Faixas", _texto(meta.get("faixas"))),
        ("Data(s)", _texto(meta.get("datas"))),
        ("Operador(es)", _texto(meta.get("operadores"))),
        ("Norma", _texto(meta.get("norma") or laudo.get("norma"))),
        ("Gerado em", _data_br(laudo.get("gerado_em"))),
    ]
    celula = estilos["celula"]
    rotulo = estilos["rotulo"]
    dados: list[list[Any]] = []
    for indice in range(0, len(pares), 2):
        linha: list[Any] = []
        for chave, valor in pares[indice : indice + 2]:
            linha.extend([Paragraph(_texto(chave), rotulo), Paragraph(valor, celula)])
        if len(linha) == 2:
            linha.extend(["", ""])
        dados.append(linha)
    tabela = Table(dados, colWidths=[30 * mm, 60 * mm, 30 * mm, 60 * mm])
    tabela.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, _CINZA),
                ("BACKGROUND", (0, 0), (0, -1), _AZUL_CLARO),
                ("BACKGROUND", (2, 0), (2, -1), _AZUL_CLARO),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return tabela


def _icp_valor(item: Mapping[str, Any]) -> float:
    valor = item.get("icp")
    if valor is None:
        valor = item.get("valor")
    try:
        return float(valor or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _consolidacao_por_km(
    amostras: Sequence[Mapping[str, Any]], *, limite: float
) -> list[list[Any]]:
    """Resume as amostras por quilômetro inteiro (a partir do km inicial).

    Apenas agrega o que já veio do laudo (contagem, placas e faixa de ICP);
    não recalcula peso, fator nem faixa de conceito.
    """
    grupos: dict[int, list[Mapping[str, Any]]] = {}
    sem_km = 0
    for item in amostras:
        km = item.get("km_inicial")
        try:
            km_num = float(km)
        except (TypeError, ValueError):
            sem_km += 1
            continue
        grupos.setdefault(int(km_num), []).append(item)

    linhas: list[list[Any]] = []
    for km in sorted(grupos):
        itens = grupos[km]
        icps = [_icp_valor(item) for item in itens]
        placas = sum(int(item.get("total_placas") or 0) for item in itens)
        criticas = sum(1 for icp in icps if icp <= limite)
        linhas.append(
            [
                km,
                len(itens),
                placas,
                _num(sum(icps) / len(icps)),
                _num(min(icps)),
                _num(max(icps)),
                criticas,
            ]
        )
    if sem_km:
        linhas.append(["—", sem_km, "—", "—", "—", "—", "—"])
    return linhas


def gerar_pdf(laudo: Mapping[str, Any], *, viagem: str = "") -> bytes:
    """Monta o laudo em PDF (A4 paisagem) e devolve os bytes."""
    estilos = _estilos()
    largura_pagina, altura_pagina = landscape(A4)
    largura_util = largura_pagina - 2 * _MARGEM

    buffer = io.BytesIO()
    doc = BaseDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=_MARGEM,
        rightMargin=_MARGEM,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"Laudo ICP - {viagem}" if viagem else "Laudo ICP",
        author="RDT01",
    )
    frame = Frame(_MARGEM, 13 * mm, largura_util, altura_pagina - 27 * mm, id="conteudo")
    doc.addPageTemplates(
        [
            PageTemplate(
                id="laudo",
                frames=[frame],
                onPage=lambda canvas, doc: _cabecalho_rodape(canvas, doc, viagem),
            )
        ]
    )

    meta = laudo.get("metadados") or {}
    trecho = laudo.get("resumo_trecho") or {}
    secoes = laudo.get("secoes") or {}
    limite = _num(laudo.get("limite_icp_critico"), 0)
    historia: list[Any] = []

    historia.append(
        Paragraph(
            "LAUDO DE AVALIAÇÃO OBJETIVA DO PAVIMENTO RÍGIDO",
            estilos["titulo"],
        )
    )
    historia.append(
        Paragraph(
            f"{_texto(laudo.get('norma'))} - item 5.5 - Viagem: {_texto(viagem)}",
            estilos["subtitulo"],
        )
    )
    historia.append(_metadados_tabela(laudo, estilos))
    historia.append(Spacer(1, 6))

    amostras = laudo.get("amostras") or []
    defeitos = laudo.get("defeitos") or []
    total_placas = sum(int(item.get("total_placas") or 0) for item in amostras)

    historia.append(Paragraph("Resumo do trecho", estilos["secao"]))
    resumo_linhas = [
        ["ICP do trecho", _num(trecho.get("icp", trecho.get("valor"))), "Conceito", _texto(trecho.get("conceito"))],
        ["N (amostras)", _texto(trecho.get("N")), "n mínimo", _texto(trecho.get("n_minimo"))],
        ["Desvio padrão (S)", _num(trecho.get("desvio_padrao")), "Erro admitido (e)", _num(trecho.get("e"))],
        ["Método", _texto(trecho.get("metodo")), "Total de amostras", _texto(laudo.get("total_amostras"))],
        ["Total de placas", _texto(total_placas), "Total de defeitos", _texto(len(defeitos))],
    ]
    historia.append(
        _tabela(
            ["Campo", "Valor", "Campo", "Valor"],
            resumo_linhas,
            estilos=estilos,
            larguras=[35 * mm, 55 * mm, 35 * mm, 55 * mm],
        )
    )

    historia.append(Paragraph("Distribuição por conceito (Anexo B)", estilos["secao"]))
    distribuicao = laudo.get("distribuicao_conceitos") or []
    historia.append(
        _tabela(
            ["Conceito", "Quantidade", "Percentual (%)", "ICP mínimo", "ICP máximo"],
            [
                [
                    item.get("conceito"),
                    item.get("quantidade"),
                    _num(item.get("percentual")),
                    _num(item.get("icp_min")),
                    _num(item.get("icp_max")),
                ]
                for item in distribuicao
            ],
            estilos=estilos,
            larguras=[50 * mm, 30 * mm, 35 * mm, 30 * mm, 30 * mm],
        )
    )

    historia.append(Paragraph("Resumo por amostra", estilos["secao"]))
    historia.append(
        _tabela(
            [
                "Amostra",
                "Rodovia",
                "KM inicial",
                "KM final",
                "Faixa",
                "Placas",
                "VDT",
                "q",
                "VDC",
                "ICP",
                "Conceito",
                "Em branco",
                f"ICP <= {limite}",
            ],
            [
                [
                    item.get("amostra"),
                    item.get("rodovia"),
                    _num(item.get("km_inicial"), 3),
                    _num(item.get("km_final"), 3),
                    item.get("faixa"),
                    item.get("total_placas"),
                    _num(item.get("vdt")),
                    item.get("q"),
                    _num(item.get("vdc")),
                    _num(item.get("icp")),
                    item.get("conceito"),
                    "sim" if item.get("em_branco") else "não",
                    "sim" if item.get("critico") else "não",
                ]
                for item in amostras
            ],
            estilos=estilos,
            destacar=[bool(item.get("critico")) for item in amostras],
        )
    )

    consolidacao = _consolidacao_por_km(
        amostras, limite=float(laudo.get("limite_icp_critico") or 40.0)
    )
    historia.append(Paragraph("Consolidação por km", estilos["secao"]))
    historia.append(
        _tabela(
            [
                "KM",
                "Amostras",
                "Placas",
                "ICP médio",
                "ICP mínimo",
                "ICP máximo",
                f"Amostras com ICP <= {limite}",
            ],
            consolidacao,
            estilos=estilos,
        )
    )

    condicao = (
        f"Rodovia {_texto(meta.get('rodovia'))}, trecho dos km "
        f"{_num(meta.get('km_inicio'), 3)} a {_num(meta.get('km_fim'), 3)}; "
        f"{_texto(laudo.get('total_amostras'))} amostras avaliadas; "
        f"ICP do trecho = {_num(trecho.get('icp', trecho.get('valor')))}; "
        f"conceito {_texto(trecho.get('conceito'))}."
    )
    historia.append(Paragraph("a) Condição geral da estrutura e comportamento", estilos["secao"]))
    historia.append(_paragrafo(estilos, condicao))

    historia.append(Paragraph("b) Conceito atribuído", estilos["secao"]))
    historia.append(
        _paragrafo(
            estilos,
            f"ICP do trecho = {_num(trecho.get('icp', trecho.get('valor')))} "
            f"({_texto(trecho.get('conceito'))}).",
        )
    )

    historia.append(
        Paragraph(
            "c) Juntas, selante, defeitos atípicos, desgaste, assentamentos e buracos",
            estilos["secao"],
        )
    )

    juntas = (secoes.get("juntas_selante") or {}).get("itens") or []
    resumo_juntas = (secoes.get("juntas_selante") or {}).get("resumo") or {}
    historia.append(
        KeepTogether(
            [
                Paragraph(
                    f"Juntas e selante (defeito 5) - amostras afetadas: "
                    f"{_texto(resumo_juntas.get('amostras_afetadas'))}; juntas afetadas: "
                    f"{_texto(resumo_juntas.get('juntas_afetadas'))}; extensão estimada: "
                    f"{_num(resumo_juntas.get('extensao_total_m'))} m.",
                    estilos["rotulo"],
                ),
                _tabela(
                    [
                        "Amostra",
                        "KM inicial",
                        "Faixa",
                        "Severidade",
                        "Juntas afetadas",
                        "Densidade (%)",
                        "Extensão (m)",
                        "VD",
                    ],
                    [
                        [
                            item.get("amostra"),
                            _num(item.get("km_inicial"), 3),
                            item.get("faixa"),
                            item.get("severidade"),
                            item.get("juntas_afetadas"),
                            _num(item.get("densidade")),
                            _num(item.get("extensao_m")),
                            _num(item.get("vd")),
                        ]
                        for item in juntas
                    ],
                    estilos=estilos,
                ),
            ]
        )
    )

    atipicos = (secoes.get("defeitos_atipicos") or {}).get("itens") or []
    historia.append(Paragraph("Defeitos atípicos", estilos["rotulo"]))
    historia.append(
        _tabela(
            ["Amostra", "KM inicial", "Faixa", "Tipo", "Descrição", "Severidade"],
            [
                [
                    item.get("amostra"),
                    _num(item.get("km_inicial"), 3),
                    item.get("faixa"),
                    item.get("tipo"),
                    item.get("nome"),
                    item.get("severidade"),
                ]
                for item in atipicos
            ],
            estilos=estilos,
        )
    )

    defeitos = laudo.get("defeitos") or []
    desgaste = [item for item in defeitos if int(item.get("tipo") or 0) == 10]
    historia.append(Paragraph("Desgaste superficial (defeito 10)", estilos["rotulo"]))
    historia.append(
        _tabela(
            ["Amostra", "KM inicial", "Faixa", "Densidade (%)", "Placas afetadas", "VD"],
            [
                [
                    item.get("amostra"),
                    _num(item.get("km_inicial"), 3),
                    item.get("faixa"),
                    _num(item.get("densidade")),
                    item.get("placas_afetadas"),
                    _num(item.get("vd")),
                ]
                for item in desgaste
            ],
            estilos=estilos,
        )
    )

    for chave, titulo in (("assentamentos", "Assentamentos"), ("buracos", "Buracos")):
        itens = (secoes.get(chave) or {}).get("itens") or []
        historia.append(Paragraph(titulo, estilos["rotulo"]))
        historia.append(
            _tabela(
                ["Amostra", "KM inicial", "Faixa", "Tipo", "Descrição", "Severidade"],
                [
                    [
                        item.get("amostra"),
                        _num(item.get("km_inicial"), 3),
                        item.get("faixa"),
                        item.get("tipo"),
                        item.get("nome"),
                        item.get("severidade"),
                    ]
                    for item in itens
                ],
                estilos=estilos,
            )
        )

    historia.append(
        Paragraph("Todos os defeitos registrados (uma linha por amostra/defeito)", estilos["rotulo"])
    )
    historia.append(
        _tabela(
            [
                "Amostra",
                "KM inicial",
                "KM final",
                "Faixa",
                "Tipo",
                "Defeito",
                "Severidade",
                "Placas afetadas",
                "Densidade (%)",
                "VD",
                f"ICP <= {limite}",
            ],
            [
                [
                    item.get("amostra"),
                    _num(item.get("km_inicial"), 3),
                    _num(item.get("km_final"), 3),
                    item.get("faixa"),
                    item.get("tipo"),
                    item.get("nome"),
                    item.get("severidade"),
                    item.get("placas_afetadas"),
                    _num(item.get("densidade")),
                    _num(item.get("vd")),
                    "sim" if item.get("critico") else "não",
                ]
                for item in defeitos
            ],
            estilos=estilos,
            destacar=[bool(item.get("critico")) for item in defeitos],
        )
    )

    historia.append(Paragraph("d) Sugestão de alteração do conceito, se houver", estilos["secao"]))
    historia.append(_paragrafo(estilos, "—"))

    historia.append(Paragraph("e) Prováveis causas dos defeitos", estilos["secao"]))
    historia.append(_paragrafo(estilos, "—"))

    criticas = laudo.get("amostras_criticas") or []
    historia.append(
        Paragraph(f"f) Amostras com ICP <= {limite}", estilos["secao"])
    )
    historia.append(
        _tabela(
            ["Amostra", "KM inicial", "Faixa", "ICP", "Conceito"],
            [
                [
                    item.get("amostra"),
                    _num(item.get("km_inicial"), 3),
                    item.get("faixa"),
                    _num(item.get("icp")),
                    item.get("conceito"),
                ]
                for item in criticas
            ],
            estilos=estilos,
            larguras=[50 * mm, 35 * mm, 30 * mm, 30 * mm, 40 * mm],
            destacar=[True] * len(criticas),
        )
    )

    historia.append(Paragraph("g) Fichas de inspeção anexas", estilos["secao"]))
    historia.append(_paragrafo(estilos, "Anexar a ficha de inspeção de cada amostra."))

    historia.append(Paragraph("h) Assinatura do avaliador e data", estilos["secao"]))
    historia.append(
        Paragraph(
            "_________________________________________"
            "&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"
            "____ / ____ / ________",
            estilos["assinatura"],
        )
    )

    doc.build(historia)
    return buffer.getvalue()
