import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from redis import Redis
from rq import Queue
from sqlalchemy.exc import SQLAlchemyError

from src.core.config import Settings
from src.core.dependencies import get_settings_dep
from src.services import (
    analise_store,
    icp_display,
    icp_placas,
    job_store,
    viagem_store,
)
from src.services.image_processor import calcular_km_faixa
from src.utils.tipo_pista import normalizar_tipo_pista

router = APIRouter(prefix="/api/pastas", tags=["pastas"])


@router.get("/config/fontes")
async def listar_fontes(settings: Settings = Depends(get_settings_dep)):
    import json as _json
    path = settings.sources_config
    if not path.is_file():
        return {"fontes": []}
    try:
        data = _json.loads(path.read_text(encoding="utf-8"))
        return {"fontes": data.get("fontes", [])}
    except Exception:
        return {"fontes": []}

EXTENSOES_IMAGEM = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
JOBS_LIST_KEY = "rdt01:jobs"
JOBS_LIST_MAX = 5000


def _get_redis(settings: Settings) -> Redis:
    return Redis.from_url(settings.redis_url)


def _get_queue(settings: Settings) -> Queue:
    return Queue("rdt01-processing", connection=_get_redis(settings))


def _normalizar_viagem(nome: str) -> str:
    """Remove espaços em branco das bordas do nome da viagem."""
    return nome.strip() if nome else ""


def _normalizar_tamanho_amostra(valor: object) -> int:
    """Valida as placas por amostra do ICP (DNIT 062: de preferência 20)."""
    if valor is None:
        return icp_placas.TAMANHO_AMOSTRA
    if isinstance(valor, bool):
        raise TypeError("'tamanho_amostra' deve ser um inteiro")
    if isinstance(valor, int):
        inteiro = valor
    elif isinstance(valor, float) and valor.is_integer():
        inteiro = int(valor)
    elif isinstance(valor, str) and valor.strip().lstrip("+").isdigit():
        inteiro = int(valor.strip())
    else:
        raise ValueError("'tamanho_amostra' deve ser um inteiro >= 1")
    if inteiro < 1:
        raise ValueError("'tamanho_amostra' deve ser >= 1")
    return inteiro


def _normalizar_juntas(juntas: dict) -> dict:
    """Valida a calibração de juntas opcional do processamento ICP.

    Aceita ``juntas_km`` (lista de KM absolutos), ``periodo_m`` e ``fase_m``.
    Qualquer outra chave é ignorada; valores inválidos viram 400.
    """
    saida: dict = {}
    if juntas.get("juntas_km") is not None:
        valores = juntas["juntas_km"]
        if not isinstance(valores, list):
            raise TypeError("'juntas_km' deve ser uma lista")
        saida["juntas_km"] = [float(v) for v in valores]
    if juntas.get("periodo_m") is not None:
        saida["periodo_m"] = float(juntas["periodo_m"])
        if saida["periodo_m"] <= 0:
            raise ValueError("'periodo_m' deve ser positivo")
    if juntas.get("fase_m") is not None:
        saida["fase_m"] = float(juntas["fase_m"])
    return saida


def _resolver_viagem(settings: Settings, nome: str) -> Path | None:
    """Resolve a pasta da viagem tolerando espaços nas bordas do nome.

    1. tenta caminho exato;
    2. tenta nome com strip;
    3. varre dados/ procurando pasta cujo nome (strip) coincida.
    """
    if not nome:
        return None
    base = settings.dados_dir
    candidato = base / nome
    if candidato.is_dir():
        return candidato
    limpo = _normalizar_viagem(nome)
    if limpo and limpo != nome:
        candidato = base / limpo
        if candidato.is_dir():
            return candidato
    if limpo:
        for p in base.iterdir():
            if p.is_dir() and p.name.strip() == limpo:
                return p
    return None


@router.get("/listar")
async def listar_conteudo(
    caminho: str = Query("", description="Caminho da pasta a listar"),
    settings: Settings = Depends(get_settings_dep),
):
    if not caminho:
        raizes: list[dict] = []
        for p in Path("/").iterdir():
            if p.is_dir():
                raizes.append({"nome": p.name, "caminho": str(p), "tipo": "pasta"})
        return {"atual": "/", "pastas": raizes, "arquivos": []}

    path = Path(caminho)
    if not path.exists():
        raise HTTPException(404, "Pasta não encontrada")
    if not path.is_dir():
        raise HTTPException(400, "Caminho informado não é uma pasta")

    try:
        pastas: list[dict] = []
        arquivos: list[dict] = []

        for entry in sorted(path.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
            info = {"nome": entry.name, "caminho": str(entry.absolute())}
            if entry.is_dir():
                info["tipo"] = "pasta"
                pastas.append(info)
            elif entry.is_file() and entry.suffix.lower() in EXTENSOES_IMAGEM:
                info["tipo"] = "imagem"
                info["tamanho"] = entry.stat().st_size
                arquivos.append(info)

        return {
            "atual": str(path.absolute()),
            "pai": str(path.parent) if path.parent != path else None,
            "pastas": pastas,
            "arquivos": arquivos,
        }
    except PermissionError:
        raise HTTPException(403, "Sem permissão para acessar esta pasta")


@router.post("/processar")
async def processar_imagens(
    body: dict,
    settings: Settings = Depends(get_settings_dep),
):
    pasta_origem = body.get("pasta_origem", "")
    viagem_nome = _normalizar_viagem(body.get("viagem_nome", "sem_nome"))
    km_inicial = body.get("km_inicial")
    km_final = body.get("km_final")
    tipo_pista = body.get("tipo_pista", "simples")
    sentido = body.get("sentido", "crescente")
    faixa = body.get("faixa")
    tipo_analise = str(body.get("tipo_analise") or "igg").lower()

    try:
        tipo_pista = normalizar_tipo_pista(tipo_pista)
    except ValueError as e:
        raise HTTPException(400, str(e))

    if tipo_analise not in ("igg", "icp"):
        raise HTTPException(400, "Campo 'tipo_analise' deve ser 'igg' ou 'icp'")

    # Tamanho da amostra do ICP (placas por amostra). Só se aplica ao rígido; no
    # IGG é ignorado. Default: preferência da DNIT 062/2004-PRO (20).
    tamanho_amostra: int | None = None
    if tipo_analise == "icp":
        try:
            tamanho_amostra = _normalizar_tamanho_amostra(
                body.get("tamanho_amostra")
            )
        except (TypeError, ValueError) as e:
            raise HTTPException(400, f"Tamanho da amostra inválido: {e}")

    juntas = body.get("juntas")
    if juntas is not None:
        if not isinstance(juntas, dict):
            raise HTTPException(400, "Campo 'juntas' deve ser um objeto")
        try:
            juntas = _normalizar_juntas(juntas)
        except (TypeError, ValueError) as e:
            raise HTTPException(400, f"Calibração de juntas inválida: {e}")

    if tipo_analise == "icp" and km_inicial is None:
        raise HTTPException(400, "O processamento ICP exige 'km_inicial'")

    if not viagem_nome:
        raise HTTPException(400, "Campo 'viagem_nome' é obrigatório")

    if not pasta_origem:
        raise HTTPException(400, "Campo 'pasta_origem' é obrigatório")

    origem = Path(pasta_origem)
    if not origem.is_dir():
        raise HTTPException(404, f"Pasta não encontrada: {pasta_origem}")

    queue = _get_queue(settings)
    meta = {
        "viagem": viagem_nome,
        "pasta": str(origem),
        "km_inicial": km_inicial,
        "km_final": km_final,
        "tipo_pista": tipo_pista,
        "sentido": sentido,
        "faixa": faixa,
        "tipo_analise": tipo_analise,
    }
    if juntas:
        meta["juntas"] = juntas
    if tamanho_amostra is not None:
        meta["tamanho_amostra"] = tamanho_amostra
    job = queue.enqueue(
        "src.jobs.processar_imagens_job",
        pasta_origem=str(origem),
        viagem_nome=viagem_nome,
        km_inicial=km_inicial,
        km_final=km_final,
        tipo_pista=tipo_pista,
        sentido=sentido,
        faixa=faixa,
        tipo_analise=tipo_analise,
        juntas=juntas,
        tamanho_amostra=tamanho_amostra,
        job_timeout=7200 if tipo_analise == "icp" else 3600,
        result_ttl=-1,
        failure_ttl=-1,
        meta=meta,
    )

    r = _get_redis(settings)
    r.lpush(JOBS_LIST_KEY, job.id)
    r.ltrim(JOBS_LIST_KEY, 0, JOBS_LIST_MAX - 1)

    job_store.registrar_job(
        rq_job_id=job.id,
        viagem_nome=viagem_nome,
        tipo="concatenacao",
        meta=meta,
    )

    return {"status": "queued", "job_id": job.id}


@router.get("/status/{job_id}")
async def job_status(job_id: str, settings: Settings = Depends(get_settings_dep)):
    # Banco é a fonte do histórico (RDT1-13); Redis é o fallback da transição.
    entrada = job_store.obter_job(job_id)
    if entrada is not None:
        result: dict = {"status": entrada["status"]}
        if entrada["status"] == "finished":
            resultado = entrada.get("resultado")
            result["resultado"] = resultado
            if resultado:
                if "lotes" in resultado:
                    result["total_lotes"] = len(resultado["lotes"])
                elif "total_imagens" in resultado:
                    result["total_imagens"] = resultado["total_imagens"]
        elif entrada["status"] == "failed":
            result["error"] = entrada.get("error", "")
        return result

    queue = _get_queue(settings)
    try:
        job = queue.fetch_job(job_id)
    except Exception:
        raise HTTPException(404, "Job não encontrado")

    if job is None:
        raise HTTPException(404, "Job não encontrado")

    result: dict = {"status": job.get_status()}

    if job.is_finished:
        result["resultado"] = job.result
        if job.result:
            if "lotes" in job.result:
                result["total_lotes"] = len(job.result["lotes"])
            elif "total_imagens" in job.result:
                result["total_imagens"] = job.result["total_imagens"]
    elif job.is_failed:
        result["error"] = str(job.exc_info)

    return result


@router.get("/jobs")
async def listar_jobs(settings: Settings = Depends(get_settings_dep)):
    # Banco é a fonte do histórico (RDT1-13). Se ainda não houver registros
    # (ex.: jobs antigos só no Redis), cai no legado.
    do_banco = job_store.listar_jobs()
    if do_banco:
        return do_banco

    r = _get_redis(settings)
    queue = _get_queue(settings)
    raw_ids = r.lrange(JOBS_LIST_KEY, 0, JOBS_LIST_MAX - 1)
    job_ids = [jid.decode("utf-8") for jid in raw_ids]

    jobs: list[dict] = []
    for jid in job_ids:
        job = queue.fetch_job(jid)
        if job is None:
            continue
        entry: dict = {
            "job_id": job.id,
            "status": job.get_status(),
            "meta": job.meta,
            "progress": {
                "current_lote": job.meta.get("current_lote"),
                "total_lotes": job.meta.get("total_lotes"),
                "progress_msg": job.meta.get("progress_msg"),
            } if job.meta else None,
            "criado_em": job.created_at.isoformat() if job.created_at else None,
            "tempo_total": job.enqueued_at.isoformat() if job.enqueued_at else None,
        }
        if job.is_finished:
            entry["resultado"] = job.result
        elif job.is_failed:
            entry["error"] = str(job.exc_info)
        jobs.append(entry)

    return jobs


@router.delete("/jobs/{job_id}")
async def deletar_job(job_id: str, settings: Settings = Depends(get_settings_dep)):
    """Remove um job da lista/Redis e apaga os dados que ele produziu em disco."""
    import shutil as _shutil

    r = _get_redis(settings)
    queue = _get_queue(settings)

    job = queue.fetch_job(job_id)
    entrada_db = None
    if job is None:
        # Após um flush do Redis o job continua no banco (RDT1-13).
        entrada_db = job_store.obter_job(job_id)
        if entrada_db is None:
            raise HTTPException(404, "Job não encontrado")

    meta = (job.meta if job is not None else entrada_db.get("meta")) or {}
    viagem = meta.get("viagem")
    tipo = meta.get("tipo")
    tipo_modelo = meta.get("tipo_modelo")

    dados_removidos: list[str] = []
    if viagem:
        if tipo == "upload_zip":
            pasta_base = settings.dados_dir / "uploads"
            pasta = pasta_base / viagem.strip()
            if not pasta.is_dir():
                for p in pasta_base.iterdir():
                    if p.is_dir() and p.name.strip() == viagem.strip():
                        pasta = p
                        break
            if pasta.is_dir():
                _shutil.rmtree(pasta, ignore_errors=True)
                dados_removidos.append(str(pasta))
        elif tipo_modelo:
            base = _resolver_viagem(settings, viagem)
            if base is None:
                base = settings.dados_dir / viagem
            for nome in ("analise_completa.json", "parametros_adicionais.json"):
                arquivo = base / nome
                if arquivo.is_file():
                    arquivo.unlink(missing_ok=True)
                    dados_removidos.append(str(arquivo))
        elif meta.get("pasta"):
            base = _resolver_viagem(settings, viagem)
            if base is not None and base.is_dir():
                _shutil.rmtree(base, ignore_errors=True)
                dados_removidos.append(str(base))

    if job is not None:
        job.delete(remove_from_queue=True)
    r.lrem(JOBS_LIST_KEY, 0, job_id)
    job_store.remover_job(job_id)

    return {
        "status": "removido",
        "job_id": job_id,
        "dados_removidos": dados_removidos,
    }


def _faixas_da_viagem(
    settings: Settings, viagem_nome: str
) -> tuple[Path, list[dict]] | None:
    """Metadados das faixas da viagem (banco preferencial, JSON como fallback).

    Devolve ``(base, faixas)`` ou ``None`` se a viagem não existir.
    """
    base = _resolver_viagem(settings, viagem_nome)
    if base is None:
        return None

    do_banco = viagem_store.listar_faixas_viagem(viagem_nome)
    if do_banco is not None:
        return base, list(do_banco.get("faixas", []))

    import json as _json

    faixas: list[dict] = []
    for meta_path in sorted(base.glob("lote_*_meta.json")):
        try:
            meta = _json.loads(meta_path.read_text(encoding="utf-8"))
            bloco = meta.get("bloco", {})
            for faixa in meta.get("faixas", []):
                faixa["_bloco"] = bloco
                faixas.append(faixa)
        except Exception:
            continue
    return base, faixas


@router.get("/faixas/{viagem_nome}")
async def listar_faixas(viagem_nome: str, settings: Settings = Depends(get_settings_dep)):
    """Lista todas as faixas de 5m de uma viagem com seus metadados.

    O banco é a fonte preferencial (RDT1-11); se a viagem ainda não estiver no
    banco, cai nos ``lote_*_meta.json`` legados.
    """
    dados = _faixas_da_viagem(settings, viagem_nome)
    if dados is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")
    base, faixas = dados
    return {
        "viagem": base.name,
        "total_faixas": len(faixas),
        "faixas": faixas,
    }


def _recortar_intervalo(
    base: Path, faixas: list[dict], km_inicio: float, km_fim: float
) -> bytes | None:
    """Recorta e empilha as faixas cobrindo ``[km_inicio, km_fim]`` (1 imagem).

    Serve à visualização de N placas contíguas. A escala é a de display
    (1024 px/m, a mesma das faixas ``lote_XXXX_faixa_N.png``), então o recorte
    de cada faixa é proporcional ao trecho de KM dentro dela.
    """
    import cv2
    import numpy as np

    trechos = []
    for faixa in sorted(faixas, key=lambda f: float(f["km_inicio"])):
        f_ini = float(faixa["km_inicio"])
        f_fim = float(faixa["km_fim"])
        ini = max(km_inicio, f_ini)
        fim = min(km_fim, f_fim)
        if fim <= ini:
            continue
        caminho = base / str(faixa["arquivo"])
        if not caminho.is_file():
            continue
        imagem = cv2.imread(str(caminho))
        if imagem is None:
            continue
        altura = imagem.shape[0]
        span = f_fim - f_ini
        if span <= 0 or altura <= 0:
            continue
        y0 = int(round((ini - f_ini) / span * altura))
        y1 = int(round((fim - f_ini) / span * altura))
        y0 = max(0, min(altura, y0))
        y1 = max(0, min(altura, y1))
        if y1 <= y0:
            continue
        trechos.append(imagem[y0:y1])

    if not trechos:
        return None
    bloco = np.vstack(trechos)
    ok, buffer = cv2.imencode(".png", bloco)
    return buffer.tobytes() if ok else None


@router.get("/intervalo/{viagem_nome}")
def servir_intervalo(
    viagem_nome: str,
    km_inicio: float = Query(..., description="KM inicial do recorte"),
    km_fim: float = Query(..., description="KM final do recorte"),
    settings: Settings = Depends(get_settings_dep),
):
    """Serve uma imagem única recortada de ``km_inicio`` a ``km_fim`` (ICP).

    Usada pelo modo de inspeção para mostrar N placas contíguas como uma imagem
    só. Só visualização: não altera detecção/cálculo."""
    if km_fim <= km_inicio:
        raise HTTPException(400, "'km_fim' deve ser maior que 'km_inicio'")
    dados = _faixas_da_viagem(settings, viagem_nome)
    if dados is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")
    base, faixas = dados
    png = _recortar_intervalo(base, faixas, km_inicio, km_fim)
    if png is None:
        raise HTTPException(404, "Sem faixas para o intervalo solicitado")
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


def _cache_display(base: Path, chave: str, sufixo: str) -> Path:
    pasta = base / ".cache_display"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / f"{sufixo}_{chave}.jpg"


def _servir_do_cache(caminho: Path, request: Request, media_type: str) -> Response:
    stat = caminho.stat()
    etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
    if etag == request.headers.get("if-none-match"):
        return Response(status_code=304)
    return Response(
        content=caminho.read_bytes(),
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400", "ETag": etag},
    )


@router.get("/imagem/{viagem_nome}")
def servir_imagem(
    viagem_nome: str,
    request: Request,
    arquivo: str | None = Query(None, description="Faixa/bloco (ex.: lote_0001_20m.png)"),
    km_inicio: float | None = Query(None, description="KM inicial (modo inspeção)"),
    km_fim: float | None = Query(None, description="KM final (modo inspeção)"),
    largura_max: int = Query(1024, ge=256, le=8192),
    qualidade: int = Query(60, ge=1, le=100),
    settings: Settings = Depends(get_settings_dep),
):
    """Serve um thumbnail JPEG comprimido de uma faixa/bloco/intervalo do ICP.

    Substitui o PNG integral na visão geral do viewer: o browser recebe bem menos
    bytes e só pede alta resolução (tiles) ao dar zoom.
    """
    dados = _faixas_da_viagem(settings, viagem_nome)
    if dados is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")
    base, faixas = dados
    if arquivo is None and (km_inicio is None or km_fim is None):
        raise HTTPException(400, "Informe 'arquivo' ou 'km_inicio'/'km_fim'")
    if arquivo is not None and ("/" in arquivo or "\\" in arquivo or ".." in arquivo):
        raise HTTPException(400, "Nome de arquivo inválido")
    if km_inicio is not None and km_fim is not None and km_fim <= km_inicio:
        raise HTTPException(400, "'km_fim' deve ser maior que 'km_inicio'")

    params = {"largura_max": largura_max, "qualidade": qualidade}
    chave = icp_display.chave_cache(base, faixas, params, arquivo, km_inicio, km_fim)
    caminho = _cache_display(base, chave, "thumb")
    if not caminho.is_file():
        jpg = icp_display.thumbnail_item_jpeg(
            base, faixas, arquivo, km_inicio, km_fim, largura_max, qualidade
        )
        if jpg is None:
            raise HTTPException(404, "Imagem não encontrada para o item solicitado")
        caminho.write_bytes(jpg)
    return _servir_do_cache(caminho, request, "image/jpeg")


@router.get("/tile/{viagem_nome}")
def servir_tile(
    viagem_nome: str,
    request: Request,
    x: int = Query(..., ge=0, description="Coordenada X no display (KM)"),
    y: int = Query(..., ge=0, description="Coordenada Y no display (lateral)"),
    tamanho: int = Query(256, ge=64, le=2048),
    arquivo: str | None = Query(None),
    km_inicio: float | None = Query(None),
    km_fim: float | None = Query(None),
    qualidade: int = Query(85, ge=1, le=100),
    settings: Settings = Depends(get_settings_dep),
):
    """Serve um tile JPEG em alta resolução (já rotacionado) do item do ICP.

    O tile é recortado na imagem-fonte e rotacionado para a orientação do
    display; o frontend só pede os tiles da viewport no zoom.
    """
    dados = _faixas_da_viagem(settings, viagem_nome)
    if dados is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")
    base, faixas = dados
    if arquivo is None and (km_inicio is None or km_fim is None):
        raise HTTPException(400, "Informe 'arquivo' ou 'km_inicio'/'km_fim'")
    if arquivo is not None and ("/" in arquivo or "\\" in arquivo or ".." in arquivo):
        raise HTTPException(400, "Nome de arquivo inválido")
    if km_inicio is not None and km_fim is not None and km_fim <= km_inicio:
        raise HTTPException(400, "'km_fim' deve ser maior que 'km_inicio'")

    params = {"x": x, "y": y, "tamanho": tamanho, "qualidade": qualidade}
    chave = icp_display.chave_cache(base, faixas, params, arquivo, km_inicio, km_fim)
    caminho = _cache_display(base, chave, "tile")
    if not caminho.is_file():
        imagem = icp_display.imagem_fonte(base, faixas, arquivo, km_inicio, km_fim)
        if imagem is None:
            raise HTTPException(404, "Imagem não encontrada para o item solicitado")
        jpg = icp_display.tile_jpeg(imagem, x, y, tamanho, qualidade)
        if jpg is None:
            raise HTTPException(404, "Tile fora dos limites da imagem")
        caminho.write_bytes(jpg)
    return _servir_do_cache(caminho, request, "image/jpeg")


_BLOCO_20M_RE = re.compile(r"^lote_(\d+)_20m\.png$")


def _montar_bloco_20m(base: Path, arquivo: str) -> Path | None:
    """Gera sob demanda a imagem de 20 m empilhando as faixas de 5 m do bloco.

    Só atua em nomes ``lote_XXXX_20m.png``. A faixa 0 é o topo (menor KM), então
    empilhar as faixas em ordem crescente reproduz os 20 m do bloco sem
    reprocessar a viagem. Serve apenas à visualização; a detecção/cálculo do ICP
    continua por faixa de 5 m.
    """
    casamento = _BLOCO_20M_RE.match(arquivo)
    if not casamento:
        return None
    indice = int(casamento.group(1))
    faixas = list(base.glob(f"lote_{indice:04d}_faixa_*.png"))
    if not faixas:
        return None
    faixas.sort(key=lambda p: int(p.stem.rsplit("_", 1)[-1]))
    import os

    import cv2
    import numpy as np

    imagens = [img for img in (cv2.imread(str(p)) for p in faixas) if img is not None]
    if not imagens:
        return None
    destino = base / arquivo
    temporario = destino.with_name(destino.name + ".tmp.png")
    cv2.imwrite(str(temporario), np.vstack(imagens))
    os.replace(temporario, destino)
    return destino


@router.get("/faixa/{viagem_nome}/{arquivo}")
async def servir_faixa(viagem_nome: str, arquivo: str, request: Request, settings: Settings = Depends(get_settings_dep)):
    """Serve uma faixa de 5m (PNG). Com cache HTTP (ETag/Last-Modified) para o
    navegador reutilizar o download ao navegar entre faixas.

    Se ``arquivo`` for ``lote_XXXX_20m.png`` e ainda não existir, monta o bloco de
    20 m a partir das faixas de 5 m já geradas (visualização)."""
    base = _resolver_viagem(settings, viagem_nome)
    if base is None:
        raise HTTPException(404, "Viagem não encontrada")
    caminho = base / arquivo
    if not caminho.is_file():
        caminho = _montar_bloco_20m(base, arquivo) or caminho
    if not caminho.is_file():
        raise HTTPException(404, "Faixa não encontrada")
    stat = caminho.stat()
    etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
    last_modified = stat.st_mtime
    if etag == request.headers.get("if-none-match") or request.headers.get("if-modified-since") == _formato_http(last_modified):
        return Response(status_code=304)
    return FileResponse(
        str(caminho),
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=86400",
            "ETag": etag,
            "Last-Modified": _formato_http(last_modified),
        },
    )


def _formato_http(timestamp: float) -> str:
    """Formata timestamp unix em HTTP-date (RFC 7231)."""
    import email.utils
    return email.utils.formatdate(timestamp, usegmt=True)


PREVIEW_REDIS_KEY = "rdt01:preview:{}"
PREVIEW_LRU_KEY = "rdt01:preview:lru"
PREVIEW_LRU_MAX = 64  # ~64 previews de ~200KB ≈ 13MB de RAM

@router.get("/faixa/{viagem_nome}/{arquivo}/preview")
async def servir_preview_faixa(viagem_nome: str, arquivo: str, request: Request, settings: Settings = Depends(get_settings_dep)):
    """Serve um preview JPEG (largura máx ~1024px) da faixa, cacheado no Redis
    (LRU limitado). Navegação usa o preview; o PNG cheio só é pedido ao editar."""
    base = _resolver_viagem(settings, viagem_nome)
    if base is None:
        raise HTTPException(404, "Viagem não encontrada")
    caminho = base / arquivo
    if not caminho.is_file():
        raise HTTPException(404, "Faixa não encontrada")

    r = _get_redis(settings)
    chave = PREVIEW_REDIS_KEY.format(f"{viagem_nome}:{arquivo}")
    dados = r.get(chave)

    if dados is None:
        import io as _io
        import cv2 as _cv2
        img = _cv2.imread(str(caminho))
        if img is None:
            raise HTTPException(500, "Não foi possível ler a faixa")
        h, w = img.shape[:2]
        max_w = 1024
        if w > max_w:
            escala = max_w / w
            img = _cv2.resize(img, (max_w, int(h * escala)), interpolation=_cv2.INTER_AREA)
        ok, buf = _cv2.imencode(".jpg", img, [_cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            raise HTTPException(500, "Falha ao gerar preview")
        dados = buf.tobytes()
        r.set(chave, dados, ex=7 * 24 * 3600)  # TTL 7 dias

        # Mantém LRU limitado: remove o mais antigo se exceder o máximo
        r.rpush(PREVIEW_LRU_KEY, chave)
        total = r.llen(PREVIEW_LRU_KEY)
        if total > PREVIEW_LRU_MAX:
            excedente = r.lrange(PREVIEW_LRU_KEY, 0, total - PREVIEW_LRU_MAX - 1)
            for velho in excedente:
                r.delete(velho)
                r.lrem(PREVIEW_LRU_KEY, 0, velho)

    etag = f'"{len(dados):x}-{arquivo[-8:]}"'
    if etag == request.headers.get("if-none-match"):
        return Response(status_code=304)
    return Response(
        content=dados,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=3600", "ETag": etag},
    )


@router.get("/meta/{viagem_nome}/{bloco_indice}")
async def obter_meta_bloco(viagem_nome: str, bloco_indice: int, settings: Settings = Depends(get_settings_dep)):
    """Retorna os metadados de um bloco específico (banco; fallback JSON)."""
    import json as _json

    do_banco = viagem_store.obter_meta_bloco(viagem_nome, bloco_indice)
    if do_banco is not None:
        return do_banco

    base = _resolver_viagem(settings, viagem_nome)
    if base is None:
        raise HTTPException(404, "Viagem não encontrada")
    meta_path = base / f"lote_{bloco_indice:04d}_meta.json"
    if not meta_path.is_file():
        raise HTTPException(404, "Metadados não encontrados para este bloco")

    try:
        meta = _json.loads(meta_path.read_text(encoding="utf-8"))
        return meta
    except Exception as e:
        raise HTTPException(500, f"Erro ao ler metadados: {e}")


@router.post("/analisar/{viagem_nome}")
async def iniciar_inferencia(
    viagem_nome: str,
    body: dict = {},
    settings: Settings = Depends(get_settings_dep),
):
    tipo_modelo = body.get("tipo_modelo", "igg")
    tipo_pista = body.get("tipo_pista", "simples")
    sentido = body.get("sentido", "crescente")
    faixa = body.get("faixa")
    try:
        tipo_pista = normalizar_tipo_pista(tipo_pista)
    except ValueError as e:
        raise HTTPException(400, str(e))
    viagem_nome = _normalizar_viagem(viagem_nome)
    destino = _resolver_viagem(settings, viagem_nome)
    if destino is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")
    viagem_nome = destino.name
    queue = _get_queue(settings)
    meta = {
        "viagem": viagem_nome,
        "tipo_modelo": tipo_modelo,
        "tipo_pista": tipo_pista,
        "sentido": sentido,
        "faixa": faixa,
    }
    job = queue.enqueue(
        "src.jobs.processar_inferencia_job",
        viagem_nome=viagem_nome,
        tipo_modelo=tipo_modelo,
        tipo_pista=tipo_pista,
        sentido=sentido,
        faixa=faixa,
        job_timeout=7200,
        result_ttl=-1,
        failure_ttl=-1,
        meta=meta,
    )
    r = _get_redis(settings)
    r.lpush(JOBS_LIST_KEY, job.id)
    r.ltrim(JOBS_LIST_KEY, 0, JOBS_LIST_MAX - 1)
    job_store.registrar_job(
        rq_job_id=job.id,
        viagem_nome=viagem_nome,
        tipo="inferencia",
        meta=meta,
    )
    return {"status": "queued", "job_id": job.id}

@router.get("/analise/{viagem_nome}")
async def obter_analise(viagem_nome: str, settings: Settings = Depends(get_settings_dep)):
    import json as _json
    import re as _re

    base = _resolver_viagem(settings, viagem_nome)
    if base is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")

    # Banco é a fonte preferencial (RDT1-12); JSON legado é o fallback.
    analise = analise_store.carregar_analise(base.name)
    if analise is None:
        json_path = base / "analise_completa.json"
        if not json_path.is_file():
            raise HTTPException(404, "Análise ainda não realizada para esta viagem")
        analise = _json.loads(json_path.read_text(encoding="utf-8"))

    config_path = base / "viagem_config.json"
    viagem_config: dict = {}
    do_banco = viagem_store.ler_config_viagem(base.name)
    if do_banco is not None:
        viagem_config = do_banco
    elif config_path.is_file():
        viagem_config = _json.loads(config_path.read_text(encoding="utf-8"))

    # Normaliza campo tipo_faixa -> tipo_pista e o vocabulário legado
    # `duplicada` -> `dupla` (compatibilidade com versões antigas).
    if "tipo_faixa" in viagem_config and "tipo_pista" not in viagem_config:
        viagem_config["tipo_pista"] = viagem_config.pop("tipo_faixa")
    try:
        viagem_config["tipo_pista"] = normalizar_tipo_pista(viagem_config["tipo_pista"])
    except (KeyError, ValueError):
        pass

    parametros_por_km = analise_store.carregar_parametros(base.name)
    if not parametros_por_km:
        parametros_path = base / "parametros_adicionais.json"
        parametros_por_km = {}
        if parametros_path.is_file():
            try:
                parametros_por_km = _json.loads(parametros_path.read_text(encoding="utf-8"))
            except Exception:
                parametros_por_km = {}

    def _faixa_num(nome: str) -> int:
        """Extrai o índice numérico do nome da faixa (ex: lote_0000_faixa_2.png -> 2)."""
        digits = _re.findall(r"\d+", nome)
        return int(digits[-1]) if digits else 0

    def _bloco_num(nome: str) -> int:
        """Extrai o índice do bloco do nome (ex: lote_0003_faixa_1.png -> 3)."""
        match = _re.search(r"lote_(\d+)", nome)
        return int(match.group(1)) if match else 0

    # Ordena faixas por bloco + índice
    faixas_ordenadas = sorted(analise.keys(), key=lambda n: (_bloco_num(n), _faixa_num(n)))

    imagens = []
    for seq_idx, nome in enumerate(faixas_ordenadas):
        dados = analise[nome]
        # Compatibilidade: formato antigo (lista) vs novo (dict com deteccoes + faixa_meta)
        if isinstance(dados, list):
            deteccoes = dados
            faixa_meta = None
        else:
            deteccoes = dados.get("deteccoes", [])
            faixa_meta = dados.get("faixa_meta")

        img_path = base / nome
        existe = img_path.is_file()

        # Calcula KM a partir dos metadados da faixa
        km = None
        if faixa_meta:
            km = faixa_meta.get("km_inicio")
        elif viagem_config.get("km_inicial") is not None:
            bloco_idx = _bloco_num(nome)
            faixa_idx = _faixa_num(nome)
            km, _ = calcular_km_faixa(
                viagem_config["km_inicial"],
                viagem_config.get("sentido", "crescente"),
                bloco_idx,
                faixa_idx,
            )

        imagens.append({
            "arquivo": nome,
            "bloco_index": _bloco_num(nome),
            "faixa_index": _faixa_num(nome),
            "lote_index": seq_idx,
            "km": km,
            "existe_imagem": existe,
            "total_deteccoes": len(deteccoes),
            "deteccoes": deteccoes,
        })

    return {
        "viagem": base.name,
        "config": viagem_config,
        "total_imagens": len(imagens),
        "imagens": imagens,
        "parametros_por_km": parametros_por_km,
    }


@router.post("/analise/{viagem_nome}/salvar")
async def salvar_analise_editada(
    viagem_nome: str,
    body: dict,
    settings: Settings = Depends(get_settings_dep),
):
    import json as _json

    base = _resolver_viagem(settings, viagem_nome)
    if base is None:
        raise HTTPException(404, f"Viagem não encontrada: {viagem_nome}")

    deteccoes_por_imagem = body.get("deteccoes_por_imagem")
    if not isinstance(deteccoes_por_imagem, dict):
        raise HTTPException(400, "Campo 'deteccoes_por_imagem' é obrigatório")

    parametros_por_km = body.get("parametros_por_km")
    if parametros_por_km is not None and not isinstance(parametros_por_km, dict):
        raise HTTPException(400, "Campo 'parametros_por_km' deve ser um objeto")

    # Banco é a fonte de verdade (RDT1-12): grava detecções + parâmetros em uma
    # transação curta. Sem banco/viagem, cai no JSON legado.
    imagens_db, parametros_db = 0, 0
    banco_atualizado = False
    try:
        imagens_db, parametros_db = analise_store.persistir_analise(
            viagem_nome=base.name,
            deteccoes_por_imagem=deteccoes_por_imagem,
            parametros_por_km=parametros_por_km,
        )
        banco_atualizado = True
    except (LookupError, RuntimeError, SQLAlchemyError):
        banco_atualizado = False

    json_path = base / "analise_completa.json"
    analise: dict = {}
    if json_path.is_file():
        try:
            analise = _json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            analise = {}

    atualizadas = 0
    for nome, deteccoes in deteccoes_por_imagem.items():
        if not isinstance(deteccoes, list):
            continue
        if nome not in analise:
            continue
        dados = analise[nome]
        if isinstance(dados, list):
            analise[nome] = deteccoes
        else:
            dados["deteccoes"] = deteccoes
            analise[nome] = dados
        atualizadas += 1

    parametros_atualizados = 0
    if isinstance(parametros_por_km, dict):
        parametros_atualizados = len(parametros_por_km)
        parametros_path = base / "parametros_adicionais.json"
        parametros_path.write_text(
            _json.dumps(parametros_por_km, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if analise:
        json_path.write_text(
            _json.dumps(analise, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return {
        "status": "ok",
        "imagens_atualizadas": imagens_db if banco_atualizado else atualizadas,
        "parametros_atualizados": parametros_db if banco_atualizado else parametros_atualizados,
    }
