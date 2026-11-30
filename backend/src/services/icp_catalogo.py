"""Catálogo de classes de defeitos do ICP (RDT1-50).

O catálogo traduz o rótulo usado na rotulagem para o par ``(tipo, severidade)``
consumido por :mod:`src.services.icp_calculator`. Ele vive em
``modelos/icp/config.json`` (chave ``catalogo``) para ser a fonte única também
do carregador de modelos.

Convenção (nota ``ICP/Catálogo normativo DNIT — Rígido (ICP)``):

* ``T<tipo>`` — tipo do grupo automático (severidade calculada na imagem);
* ``T<tipo>-<severidade>`` — tipo cuja severidade vai no rótulo (B/M/A);
* ``10``, ``11`` e ``15`` não têm severidade; ``20`` é registro complementar.

Norma: DNIT 060/2004-PRO (Anexo E) e DNIT 062/2004-PRO.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from src.services.icp_calculator import ITENS_SEM_SEVERIDADE

_SEVERIDADES = ("B", "M", "A")
_PADRAO_CLASSE = re.compile(r"^T(\d{1,2})(?:-([BMA]))?$")
_CAMINHO_PADRAO = (
    Path(__file__).resolve().parents[3] / "modelos" / "icp" / "config.json"
)

# Modos de rotulagem (nota ``ICP/Catálogo normativo DNIT — Rígido (ICP)``, §7).
TIPOS_AUTO = frozenset({2, 3, 7, 12, 14})  # severidade calculada na imagem
TIPOS_CLASSE = frozenset({1, 4, 5, 6, 8, 9, 13, 16, 17, 18, 19})  # no rótulo
TIPOS_SEM_SEVERIDADE = frozenset(ITENS_SEM_SEVERIDADE)  # 10, 11, 15
TIPOS_REGISTRO = frozenset({20})  # não dedutível
TIPOS_VALIDOS = frozenset(range(1, 21))


def _normalizar(classe: str) -> str:
    return str(classe).strip().upper()


def carregar_catalogo(
    caminho: Path | str | None = None,
) -> dict[str, tuple[int, str | None]]:
    """Lê ``catalogo`` do config e devolve ``classe -> (tipo, severidade)``.

    Valida o nome da classe contra o par gravado no config e recusa entrada
    malformada ou inconsistente com um ``ValueError`` explícito.
    """
    origem = Path(caminho) if caminho is not None else _CAMINHO_PADRAO
    try:
        raw = json.loads(origem.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"config do ICP não encontrado: {origem}") from exc

    bruto = raw.get("catalogo")
    if not isinstance(bruto, dict) or not bruto:
        raise ValueError(f"catálogo de defeitos ausente ou vazio: {origem}")

    catalogo: dict[str, tuple[int, str | None]] = {}
    for nome, dados in bruto.items():
        classe = _normalizar(nome)
        casamento = _PADRAO_CLASSE.match(classe)
        if casamento is None:
            raise ValueError(f"classe inválida no catálogo: {nome!r}")
        if not isinstance(dados, dict):
            raise ValueError(f"dados inválidos para a classe {classe!r}")

        tipo_classe = int(casamento.group(1))
        sev_classe = casamento.group(2)
        if not 1 <= tipo_classe <= 20:
            raise ValueError(f"tipo fora de 1–20 na classe {classe!r}")

        try:
            tipo_config = int(dados["tipo"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"classe {classe!r} sem 'tipo' inteiro") from exc

        sev_bruta = dados.get("severidade")
        sev_config = None if sev_bruta is None else _normalizar(sev_bruta)
        if sev_config is not None and sev_config not in _SEVERIDADES:
            raise ValueError(
                f"severidade inválida na classe {classe!r}: {sev_bruta!r}"
            )

        if tipo_config != tipo_classe or sev_config != sev_classe:
            raise ValueError(
                f"classe {classe!r} não bate com os dados "
                f"(tipo={tipo_config}, severidade={sev_config!r})"
            )
        if classe in catalogo:
            raise ValueError(f"classe duplicada no catálogo: {classe!r}")
        catalogo[classe] = (tipo_config, sev_config)

    _validar_catalogo(catalogo)
    return catalogo


def validar_combinacao(
    tipo: int, severidade: str | None
) -> tuple[int, str | None]:
    """Valida um par ``(tipo, severidade)`` antes do cálculo.

    ``U`` (legado para os itens sem severidade) é tratado como ``None``. Levanta
    ``ValueError`` informativo para combinação inexistente (ex.: tipo 11 com "A",
    tipo 1 sem severidade, tipo 20 com qualquer severidade).
    """
    try:
        tipo = int(tipo)
    except (TypeError, ValueError) as exc:
        raise ValueError("tipo de defeito inválido") from exc
    if tipo not in TIPOS_VALIDOS:
        raise ValueError(f"tipo de defeito inválido: {tipo!r}. Use 1 a 20.")

    sev = None if severidade is None or str(severidade).strip() == "" else _normalizar(severidade)
    if sev == "U":
        sev = None

    if tipo in TIPOS_CLASSE:
        if sev not in _SEVERIDADES:
            raise ValueError(f"o defeito {tipo} exige severidade B, M ou A")
    elif sev is not None:
        raise ValueError(
            f"o defeito {tipo} não tem severidade (recebido {severidade!r})"
        )
    return tipo, sev


def _validar_catalogo(catalogo: dict[str, tuple[int, str | None]]) -> None:
    """Garante cobertura 1–20 e o conjunto de severidades de cada modo."""
    por_tipo: dict[int, set[str | None]] = {}
    for classe, (tipo, sev) in catalogo.items():
        validar_combinacao(tipo, sev)
        por_tipo.setdefault(tipo, set()).add(sev)

    faltando = TIPOS_VALIDOS - set(por_tipo)
    if faltando:
        raise ValueError(f"catálogo sem os tipos: {sorted(faltando)}")

    for tipo in TIPOS_CLASSE:
        severidades = por_tipo[tipo]
        if severidades != set(_SEVERIDADES):
            raise ValueError(
                f"o tipo {tipo} deve ter B, M e A no catálogo; "
                f"tem {sorted(str(s) for s in severidades)}"
            )
    for tipo in TIPOS_AUTO | TIPOS_SEM_SEVERIDADE | TIPOS_REGISTRO:
        if por_tipo[tipo] != {None}:
            raise ValueError(
                f"o tipo {tipo} não deve ter severidade no catálogo; "
                f"tem {sorted(str(s) for s in por_tipo[tipo])}"
            )


@lru_cache(maxsize=1)
def catalogo() -> dict[str, tuple[int, str | None]]:
    """Catálogo padrão do repositório (carregado uma vez por processo)."""
    return carregar_catalogo()


def listar_classes() -> tuple[str, ...]:
    return tuple(catalogo())


def resolver_classe(classe: str) -> tuple[int, str | None]:
    """Resolve um rótulo do catálogo; rótulo desconhecido levanta ``ValueError``."""
    nome = _normalizar(classe)
    try:
        return catalogo()[nome]
    except KeyError as exc:
        raise ValueError(f"classe de defeito desconhecida: {classe!r}") from exc


def nome_classe(tipo: int, severidade: str | None = None) -> str:
    """Monta o rótulo canônico: ``T7`` ou ``T1-A``."""
    sev = None if severidade is None else _normalizar(severidade)
    return f"T{int(tipo)}-{sev}" if sev else f"T{int(tipo)}"


def resolver_defeito(
    tipo: int | str | None = None,
    severidade: str | None = None,
    classe: str | None = None,
) -> tuple[int, str | None]:
    """Normaliza a entrada do editor/import para ``(tipo, severidade)``.

    Aceita a classe combinada (``T4-M``) **ou** o par separado (``tipo=4``,
    ``severidade="M"``). ``T<tipo>`` (sem sufixo) usa a severidade separada
    quando ela existe — é o caso dos tipos automáticos, cuja severidade é
    calculada e chega como campo à parte. Quando classe e tipo divergem, falha
    para não persistir um rótulo incoerente.
    """
    if classe is not None and str(classe).strip() != "":
        tipo_classe, sev_classe = resolver_classe(classe)
        if tipo is not None and int(tipo) != tipo_classe:
            raise ValueError(
                f"classe {classe!r} diverge do tipo informado ({tipo!r})"
            )
        if sev_classe is not None:
            return tipo_classe, sev_classe
        if tipo_classe in ITENS_SEM_SEVERIDADE:
            return tipo_classe, "U"
        if tipo_classe in TIPOS_REGISTRO:
            return tipo_classe, None
        # Tipos automáticos: a classe não traz severidade; usa a separada.
        if severidade is not None and str(severidade).strip() not in ("", "U"):
            sev = _normalizar(severidade)
            if sev not in _SEVERIDADES:
                raise ValueError(f"severidade inválida: {severidade!r}")
            return tipo_classe, sev
        return tipo_classe, None

    try:
        tipo_int = int(tipo)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError("tipo de defeito inválido") from exc
    sev = None if severidade is None or str(severidade).strip() == "" else _normalizar(severidade)
    return tipo_int, sev
