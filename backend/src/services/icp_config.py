"""Resolve o caminho de ``modelos/icp/config.json`` de forma robusta (RDT1-60).

O layout muda entre ambientes: no repositório o código fica em
``backend/src/services`` (o ``modelos/`` está dois níveis acima do serviço),
enquanto no container (``/app``) está em ``/app/src/services`` e o
``modelos/`` em ``/app/modelos``. Um índice fixo de ``Path.parents`` acerta um
caso e erra o outro (ex.: ``/modelos/icp/config.json``), então resolvemos por
ordem de precedência:

1. ``ICP_CONFIG_PATH`` (override explícito);
2. ``MODELOS_DIR`` (definido no compose, ex.: ``/app/modelos``);
3. busca em todos os ancestrais do próprio arquivo por ``modelos/icp/config.json``;
4. ``modelos/icp/config.json`` relativo ao diretório atual.

Se nada existir, devolve o melhor palpite para a mensagem de erro.
"""
from __future__ import annotations

import os
from pathlib import Path

_RELATIVO = Path("modelos") / "icp" / "config.json"


def _de_env() -> list[Path]:
    candidatos: list[Path] = []
    override = os.environ.get("ICP_CONFIG_PATH")
    if override:
        candidatos.append(Path(override))
    modelos_dir = os.environ.get("MODELOS_DIR")
    if modelos_dir:
        candidatos.append(Path(modelos_dir) / "icp" / "config.json")
    return candidatos


def caminho_config_icp() -> Path:
    """Caminho de ``modelos/icp/config.json`` que existe, ou o melhor palpite."""
    candidatos = _de_env()
    for candidato in candidatos:
        if candidato.is_file():
            return candidato

    for pai in Path(__file__).resolve().parents:
        candidato = pai / _RELATIVO
        if candidato.is_file():
            return candidato

    do_cwd = Path.cwd() / _RELATIVO
    if do_cwd.is_file():
        return do_cwd

    # Nada encontrado: devolve o candidato de ambiente (melhor mensagem de erro).
    if candidatos:
        return candidatos[0]
    return Path(os.environ.get("MODELOS_DIR", "/app/modelos")) / "icp" / "config.json"
