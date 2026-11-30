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

_SEVERIDADES = ("B", "M", "A")
_PADRAO_CLASSE = re.compile(r"^T(\d{1,2})(?:-([BMA]))?$")
_CAMINHO_PADRAO = (
    Path(__file__).resolve().parents[3] / "modelos" / "icp" / "config.json"
)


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

    return catalogo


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
