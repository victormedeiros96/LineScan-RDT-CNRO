import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type {
  MouseEvent as ReactMouseEvent,
  PointerEvent as ReactPointerEvent,
  WheelEvent,
} from 'react'
import {
  atualizarMarcacaoIcp,
  atualizarPremarcacaoIcp,
  carregarAnalise,
  confirmarPremarcacaoIcp,
  criarMarcacaoIcp,
  descartarPremarcacaoIcp,
  getImagemUrl,
  getIcpExportUrl,
  getIcpLaudoPdfUrl,
  getTileUrl,
  importarFichaIcp,
  listarFaixas,
  listarIcp,
  listarMarcacoesIcp,
  listarPremarcacoesIcp,
  obterLaudoIcp,
  obterPlacasIcp,
  removerMarcacaoIcp,
} from '../services/api'
import type { FaixaInfo, ImagemItem } from '../services/api'
import type {
  AnaliseResponse,
  Deteccao,
  IcpForma,
  IcpInventario,
  IcpLaudo,
  IcpLaudoItem,
  IcpMarcacao,
  IcpPlaca,
  IcpPremarcacao,
  IcpResultado,
} from '../types'
import { useAppStore } from '../store'

const DEFEITO_NOMES: Record<number, string> = {
  1: 'Alçamento de placas',
  2: 'Fissura de canto',
  3: 'Placa dividida',
  4: 'Degrau de junta (escalonamento)',
  5: 'Defeito na selagem das juntas',
  6: 'Desnível pavimento-acostamento',
  7: 'Fissuras lineares',
  8: 'Grandes reparos',
  9: 'Pequenos reparos',
  10: 'Desgaste superficial',
  11: 'Bombeamento',
  12: 'Quebras localizadas',
  13: 'Passagem de nível',
  14: 'Rendilhado e escamação',
  15: 'Fissuras de retração plástica',
  16: 'Quebra de canto',
  17: 'Esborcinamento de juntas',
  18: 'Placa bailarina',
}

// Tipos cuja severidade vai no próprio rótulo (grupo classe da nota do catálogo).
const TIPOS_CLASSE = new Set([1, 4, 5, 6, 8, 9, 13, 16, 17, 18])
// Tipos cuja severidade é calculada pela geometria da marcação.
const TIPOS_AUTO = new Set([2, 3, 7, 12, 14])

const CORES_AMOSTRA = [
  '#6366f1', '#10b981', '#f59e0b', '#ef4444', '#06b6d4',
  '#ec4899', '#8b5cf6', '#84cc16', '#f97316', '#14b8a6',
]

function statusErro(err: unknown): number | undefined {
  if (typeof err === 'object' && err !== null && 'response' in err) {
    return (err as { response?: { status?: number } }).response?.status
  }
  return undefined
}

function mensagemErro(err: unknown): string {
  if (typeof err === 'object' && err !== null && 'response' in err) {
    const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((item) => (typeof item === 'string' ? item : JSON.stringify(item)))
        .join('; ')
    }
  }
  if (err instanceof Error) return err.message
  return 'Erro inesperado'
}

function normalizarConceito(conceito: string): string {
  return conceito.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
}

function classeConceito(conceito: string): string {
  const c = normalizarConceito(conceito)
  if (c.includes('excelente') || c.includes('muito bom')) return 'concept-otimo'
  if (c === 'bom') return 'concept-bom'
  if (c.includes('razoavel')) return 'concept-regular'
  if (c.includes('muito ruim') || c.includes('destruido') || c.includes('erro')) return 'concept-pessimo'
  if (c.includes('ruim')) return 'concept-ruim'
  return 'concept-regular'
}

function corAmostra(amostraId: string): string {
  let hash = 0
  for (let i = 0; i < amostraId.length; i++) hash = (hash * 31 + amostraId.charCodeAt(i)) >>> 0
  return CORES_AMOSTRA[hash % CORES_AMOSTRA.length]
}

// Cor por classe (tipo), no estilo CVAT: cada defeito tem sua cor na imagem.
const CORES_TIPO: Record<number, string> = {
  1: '#ef4444',
  2: '#f97316',
  3: '#eab308',
  4: '#84cc16',
  5: '#22c55e',
  6: '#14b8a6',
  7: '#06b6d4',
  8: '#3b82f6',
  9: '#6366f1',
  10: '#8b5cf6',
  11: '#a855f7',
  12: '#ec4899',
  13: '#f43f5e',
  14: '#fb7185',
  15: '#f59e0b',
  16: '#10b981',
  17: '#0ea5e9',
  18: '#64748b',
}

function corTipo(tipo: number): string {
  return CORES_TIPO[tipo] ?? '#3b82f6'
}

/** Severidade válida para o tipo, preservando a atual quando possível. */
function severidadeParaTipo(tipo: number, atual: string): string {
  if (TIPOS_CLASSE.has(tipo) || TIPOS_AUTO.has(tipo)) {
    const sev = String(atual).toUpperCase()
    return sev === 'A' || sev === 'M' || sev === 'B' ? sev : 'M'
  }
  return atual
}

function clamp01(valor: number): number {
  return Math.min(1, Math.max(0, valor))
}

interface Retangulo {
  x: number
  y: number
  width: number
  height: number
}

/** Retângulo em prévia durante o arrasto de mover/redimensionar uma caixa. */
interface EdicaoForma {
  marcacaoId: string
  indice: number
  rect: Retangulo
}

interface DragForma {
  marcacaoId: string
  placaId: string
  indice: number
  action: 'move' | 'resize'
  handle?: 'nw' | 'ne' | 'sw' | 'se'
  startX: number
  startY: number
  rectInicial: Retangulo
  formasOriginais: IcpForma[]
}

interface MenuClasse {
  x: number
  y: number
  marcacaoId: string
}

/**
 * Caixa da imagem original (x lateral, y = KM) → canvas rotacionado 90°.
 * ``altura`` é a altura de display da imagem atual (5120 px = 5 m por faixa,
 * 4 × 5120 px = 20 m por bloco).
 */
function paraCanvas(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  altura = 5120,
): Retangulo {
  return {
    x: altura - y2,
    y: x1,
    width: Math.max(1, y2 - y1),
    height: Math.max(1, x2 - x1),
  }
}

interface SvgBox {
  minX: number
  maxX: number
  minY: number
  maxY: number
}

/**
 * Retângulo arrastado na visão padrão (coordenadas do SVG) → fração
 * normalizada (0..1) no recorte da placa. O recorte é o crop do bbox da placa:
 * x = lateral (linhas/cols do crop) e y = KM (topo = menor KM), enquanto no SVG
 * o eixo x é o KM (invertido) e o y é a lateral.
 */
function svgParaForma(
  rect: { x0: number; y0: number; x1: number; y1: number },
  box: SvgBox,
): IcpForma {
  const largura = box.maxX - box.minX
  const altura = box.maxY - box.minY
  const lateralA = clamp01((rect.y0 - box.minY) / altura)
  const lateralB = clamp01((rect.y1 - box.minY) / altura)
  const kmA = clamp01((box.maxX - rect.x0) / largura)
  const kmB = clamp01((box.maxX - rect.x1) / largura)
  const r4 = (valor: number) => Math.round(valor * 10000) / 10000
  return {
    x: r4(Math.min(lateralA, lateralB)),
    y: r4(Math.min(kmA, kmB)),
    w: r4(Math.abs(lateralB - lateralA)),
    h: r4(Math.abs(kmB - kmA)),
  }
}

/** Fração no recorte da placa → retângulo na visão padrão (SVG). */
function formaParaSvg(forma: IcpForma, box: SvgBox): Retangulo {
  const largura = box.maxX - box.minX
  const altura = box.maxY - box.minY
  const y1 = box.minY + forma.x * altura
  const y2 = box.minY + (forma.x + forma.w) * altura
  const x1 = box.maxX - forma.y * largura
  const x2 = box.maxX - (forma.y + forma.h) * largura
  return {
    x: Math.min(x1, x2),
    y: Math.min(y1, y2),
    width: Math.abs(x2 - x1),
    height: Math.abs(y2 - y1),
  }
}

function placaVirtual(placa: IcpPlaca): boolean {
  return placa.origem_juntas === 'virtual' || placa.origem_largura === 'virtual'
}

function sobrepoeFaixa(placa: IcpPlaca, faixa: FaixaInfo): boolean {
  if (faixa.km_inicio === null || faixa.km_fim === null) return false
  return placa.km_fim > faixa.km_inicio && placa.km_inicio < faixa.km_fim
}

function placaNaFaixa(placa: IcpPlaca, faixa: FaixaInfo): Retangulo | null {
  if (faixa.km_inicio === null || faixa.km_fim === null) return null
  if (!sobrepoeFaixa(placa, faixa)) return null
  const alturaKm = faixa.km_fim - faixa.km_inicio
  if (alturaKm <= 0 || faixa.altura_px <= 0) return null

  const xs = placa.pontos_faixa
    .filter((ponto) => ponto.arquivo === faixa.arquivo)
    .map((ponto) => ponto.x)
  const eixoX = xs.length >= 2 ? xs : placa.poligono.map((ponto) => ponto[0])
  const x1 = Math.max(0, Math.min(...eixoX))
  const x2 = Math.min(4096, Math.max(...eixoX))

  const inicio = Math.max(placa.km_inicio, faixa.km_inicio)
  const fim = Math.min(placa.km_fim, faixa.km_fim)
  const y1 = ((inicio - faixa.km_inicio) / alturaKm) * faixa.altura_px
  const y2 = ((fim - faixa.km_inicio) / alturaKm) * faixa.altura_px
  return paraCanvas(x1, y1, x2, y2, faixa.altura_px)
}

const LATERAL_PX_POR_M = 1024

interface PontoCanvas {
  x: number
  y: number
}

/**
 * Polígono da placa no canvas rotacionado. Usa ``poligono_m`` (as quatro pontas
 * medidas entre as transversais) para que a área acompanhe a inclinação real das
 * juntas — o retângulo alinhado aos eixos desenhava a placa reta e deslocada em
 * relação à linha da transversal.
 */
function poligonoNaFaixa(placa: IcpPlaca, faixa: FaixaInfo): PontoCanvas[] | null {
  if (faixa.km_inicio === null || faixa.km_fim === null) return null
  const alturaKm = faixa.km_fim - faixa.km_inicio
  if (alturaKm <= 0 || faixa.altura_px <= 0) return null
  const inicioKm = faixa.km_inicio

  const converter = (km: number, lateralPx: number): PontoCanvas => ({
    x: faixa.altura_px - ((km - inicioKm) / alturaKm) * faixa.altura_px,
    y: lateralPx,
  })

  if (placa.poligono_m && placa.poligono_m.length >= 3) {
    return placa.poligono_m.map((ponto) =>
      converter(ponto.km, ponto.x_m * LATERAL_PX_POR_M),
    )
  }

  const retangulo = placaNaFaixa(placa, faixa)
  if (!retangulo) return null
  return [
    { x: retangulo.x, y: retangulo.y },
    { x: retangulo.x + retangulo.width, y: retangulo.y },
    { x: retangulo.x + retangulo.width, y: retangulo.y + retangulo.height },
    { x: retangulo.x, y: retangulo.y + retangulo.height },
  ]
}

function pontosSvg(pontos: PontoCanvas[]): string {
  return pontos.map((ponto) => `${ponto.x},${ponto.y}`).join(' ')
}

interface BlocoInfo extends FaixaInfo {
  faixas: FaixaInfo[]
}

/** Faixas de 5 m que compõem um item (bloco de 20 m ou uma faixa só). */
function faixasDoItem(item: FaixaInfo): FaixaInfo[] {
  return (item as BlocoInfo).faixas ?? [item]
}

/**
 * Agrupa as faixas de 5 m em blocos de 20 m (4 faixas). O bloco vira um item
 * "faixa-like" cuja imagem é a união das faixas: `lote_XXXX_20m.png`, gerada sob
 * demanda no backend. Só muda a visualização; a detecção/cálculo do ICP continua
 * por faixa de 5 m.
 */
function agruparBlocos(faixas: FaixaInfo[]): BlocoInfo[] {
  const porBloco = new Map<number, FaixaInfo[]>()
  faixas.forEach((faixa, posicao) => {
    const indice = faixa.bloco_indice ?? posicao
    const lista = porBloco.get(indice) ?? []
    lista.push(faixa)
    porBloco.set(indice, lista)
  })
  return Array.from(porBloco.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([indice, lista]) => {
      const ordenadas = [...lista].sort((a, b) => (a.km_inicio ?? 0) - (b.km_inicio ?? 0))
      const comKm = ordenadas.filter((f) => f.km_inicio !== null && f.km_fim !== null)
      const kmInicio = comKm.length
        ? Math.min(...comKm.map((f) => f.km_inicio as number))
        : null
      const kmFim = comKm.length ? Math.max(...comKm.map((f) => f.km_fim as number)) : null
      const altura = ordenadas.reduce((acc, f) => acc + (f.altura_px || 0), 0)
      return {
        arquivo: `lote_${String(indice).padStart(4, '0')}_20m.png`,
        faixa_index: 0,
        km_inicio: kmInicio,
        km_fim: kmFim,
        altura_px: altura || ordenadas.length * 5120,
        bloco_indice: indice,
        faixas: ordenadas,
      }
    })
}

interface JuntaGeometria {
  km: number
  origem?: string
  bloco_indice?: number
  angulo_graus?: number
  x0?: number
  x1?: number
}

/**
 * Juntas efetivamente aplicadas nos blocos (detectadas/virtuais), lidas da
 * calibração do inventário. Servem para conferir se os limites dos blocos
 * coincidem com as juntas reais na imagem.
 */
function juntasDoInventario(inventario: IcpInventario | null): JuntaGeometria[] {
  const calibracao = inventario?.calibracao as
    | { juntas_geometria?: unknown }
    | undefined
  const brutas = calibracao?.juntas_geometria
  if (!Array.isArray(brutas)) return []
  return brutas.filter(
    (junta): junta is JuntaGeometria =>
      typeof junta === 'object' &&
      junta !== null &&
      typeof (junta as { km?: unknown }).km === 'number',
  )
}

interface JanelaInfo extends FaixaInfo {
  faixas: FaixaInfo[]
}

/**
 * Agrupa N placas consecutivas numa janela contígua (km_inicio da primeira à
 * km_fim da última). A imagem da janela é recortada no backend
 * (`/pastas/intervalo`) e serve ao modo de inspeção (N placas numa imagem só).
 */
function agruparJanelas(
  placas: IcpPlaca[],
  faixas: FaixaInfo[],
  tamanho: number,
): JanelaInfo[] {
  const passo = Math.max(1, Math.floor(tamanho))
  const ordenadas = [...placas].sort((a, b) => a.km_inicio - b.km_inicio)
  const janelas: JanelaInfo[] = []
  for (let inicio = 0; inicio < ordenadas.length; inicio += passo) {
    const grupo = ordenadas.slice(inicio, inicio + passo)
    if (grupo.length === 0) continue
    const kmInicio = grupo[0].km_inicio
    const kmFim = grupo[grupo.length - 1].km_fim
    const componentes = faixas.filter(
      (faixa) => faixa.km_inicio !== null && faixa.km_fim !== null && faixa.km_fim > kmInicio && faixa.km_inicio < kmFim,
    )
    const altura = Math.round((kmFim - kmInicio) * 1000 * 1024) // 1024 px/m (display)
    janelas.push({
      arquivo: `intervalo_${inicio}`,
      faixa_index: 0,
      km_inicio: kmInicio,
      km_fim: kmFim,
      altura_px: altura > 0 ? altura : componentes.length * 5120,
      faixas: componentes,
    })
  }
  return janelas
}

const TILE_SIZE = 256
// Display isotrópico do ICP: 1024 px/m → km por px.
const KM_POR_PX = 1 / (1024 * 1000)
const LATERAL_CENTRO_PX = 2048
const LATERAL_MAX_PX = 4096
const ZOOM_TILES = 150
// Zoom máximo permite chegar perto da resolução nativa da fonte no zoom.
const ZOOM_MAX = 800
// Teto de memória do canvas de tiles (evita um backing gigante em blocos longos).
const MAX_TILE_BACKING = 8192

/** Item de imagem correspondente a uma faixa/bloco/janela do viewer. */
function itemDaFaixa(faixa: FaixaInfo): ImagemItem {
  if (
    faixa.arquivo.startsWith('intervalo_') &&
    faixa.km_inicio !== null &&
    faixa.km_fim !== null
  ) {
    return { kmInicio: faixa.km_inicio, kmFim: faixa.km_fim }
  }
  return { arquivo: faixa.arquivo }
}

function corDeteccao(classe: string): string {
  const c = classe.toLowerCase()
  if (c.includes('panela')) return '#FF0000'
  if (c.includes('remendo')) return '#4169E1'
  if (c.includes('desgaste')) return '#F97316'
  if (c.includes('exsuda')) return '#A855F7'
  if (c.includes('afunda')) return '#06B6D4'
  if (c.includes('ondula')) return '#EC4899'
  if (c.includes('escorre')) return '#3B82F6'
  if (c.includes('jacare') || c.includes('jacaré')) return '#00FF00'
  return '#FFFF00'
}

function formatarNumero(valor: number | null | undefined, casas = 2): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return '—'
  return valor.toFixed(casas)
}

export function IcpView() {
  const setCurrentView = useAppStore((s) => s.setCurrentView)
  const viagemAnaliseNome = useAppStore((s) => s.viagemAnaliseNome)

  const [viagemNome, setViagemNome] = useState(viagemAnaliseNome ?? '')
  const [resultados, setResultados] = useState<IcpResultado[]>([])
  const [laudo, setLaudo] = useState<IcpLaudo | null>(null)
  const [secaoLaudo, setSecaoLaudo] = useState('defeitos')
  const [apenasCriticos, setApenasCriticos] = useState(false)
  const [inventario, setInventario] = useState<IcpInventario | null>(null)
  const [faixas, setFaixas] = useState<FaixaInfo[]>([])
  const [analise, setAnalise] = useState<AnaliseResponse | null>(null)

  const [carregando, setCarregando] = useState(false)
  const [importando, setImportando] = useState(false)
  const [exportando, setExportando] = useState(false)
  const [erro, setErro] = useState('')
  const [aviso, setAviso] = useState('')
  const [mensagemImport, setMensagemImport] = useState('')

  const [expandidos, setExpandidos] = useState<Set<string>>(new Set())
  const [faixaSelecionada, setFaixaSelecionada] = useState('')
  const [modoVisao, setModoVisao] = useState<'bloco' | 'faixa' | 'inspecao'>('bloco')
  const [placasPorVez, setPlacasPorVez] = useState(2)
  const [opacidadeMascara, setOpacidadeMascara] = useState(60)
  const [placaSelecionada, setPlacaSelecionada] = useState<string | null>(null)
  const [marcacaoSelecionada, setMarcacaoSelecionada] = useState<string | null>(null)
  const [marcacoes, setMarcacoes] = useState<IcpMarcacao[]>([])
  const [premarcacoes, setPremarcacoes] = useState<IcpPremarcacao[]>([])
  const [premarcacoesRegistros, setPremarcacoesRegistros] = useState<IcpPremarcacao[]>([])
  const [revisandoPremarcacao, setRevisandoPremarcacao] = useState<string | null>(null)
  const [novoTipo, setNovoTipo] = useState('1')
  const [novaSeveridade, setNovaSeveridade] = useState('A')
  const [geoFissuras, setGeoFissuras] = useState('')
  const [geoAbertura, setGeoAbertura] = useState('')
  const [geoDegrau, setGeoDegrau] = useState('')
  const [geoTratada, setGeoTratada] = useState(false)
  const [geoEscamacao, setGeoEscamacao] = useState('')
  const [geoPedacos, setGeoPedacos] = useState('')
  const [geoSevMaioria, setGeoSevMaioria] = useState('B')
  const tipoSelecionado = Number(novoTipo)
  const exigeSeveridade = TIPOS_CLASSE.has(tipoSelecionado)
  const tipoAuto = TIPOS_AUTO.has(tipoSelecionado)
  const [salvandoMarcacao, setSalvandoMarcacao] = useState(false)
  const [erroMarcacao, setErroMarcacao] = useState('')
  const [modoDesenho, setModoDesenho] = useState(false)
  const [arrasto, setArrasto] = useState<{ x0: number; y0: number; x1: number; y1: number; placa: string } | null>(null)
  const [edicaoForma, setEdicaoForma] = useState<EdicaoForma | null>(null)
  const [menuClasse, setMenuClasse] = useState<MenuClasse | null>(null)
  const [zoom, setZoom] = useState(100)

  const canvasRef = useRef<HTMLCanvasElement>(null)
  const tileCanvasRef = useRef<HTMLCanvasElement>(null)
  const shellRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const dragFormaRef = useRef<DragForma | null>(null)
  const edicaoRef = useRef<EdicaoForma | null>(null)
  const dragListenersRef = useRef<{
    move: (event: globalThis.PointerEvent) => void
    up: () => void
  } | null>(null)
  const imgRef = useRef<HTMLImageElement | null>(null)
  const imgCacheRef = useRef<Map<string, HTMLImageElement>>(new Map())
  const tileCacheRef = useRef<Map<string, HTMLImageElement>>(new Map())
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [imgSize, setImgSize] = useState<{ w: number; h: number } | null>(null)
  const [viewport, setViewport] = useState({ left: 0, top: 0, width: 0, height: 0 })
  const [tileVersion, setTileVersion] = useState(0)
  const [carregandoImagem, setCarregandoImagem] = useState(false)

  const blocos = useMemo(() => agruparBlocos(faixas), [faixas])

  const janelas = useMemo(
    () => agruparJanelas(inventario?.placas ?? [], faixas, placasPorVez),
    [inventario, faixas, placasPorVez],
  )

  const faixasComPlacas = useMemo(() => {
    if (!inventario || faixas.length === 0) return [] as FaixaInfo[]
    if (modoVisao === 'inspecao') {
      return janelas.filter((janela) =>
        inventario.placas.some((placa) => sobrepoeFaixa(placa, janela)),
      )
    }
    if (modoVisao === 'bloco') {
      return blocos.filter((bloco) =>
        inventario.placas.some((placa) => sobrepoeFaixa(placa, bloco)),
      )
    }
    return faixas.filter((faixa) => inventario.placas.some((placa) => sobrepoeFaixa(placa, faixa)))
  }, [inventario, faixas, blocos, janelas, modoVisao])

  const faixaAtual = useMemo(
    () => faixasComPlacas.find((f) => f.arquivo === faixaSelecionada) ?? null,
    [faixasComPlacas, faixaSelecionada],
  )

  const indiceFaixa = useMemo(
    () => faixasComPlacas.findIndex((faixa) => faixa.arquivo === faixaSelecionada),
    [faixasComPlacas, faixaSelecionada],
  )

  const navegarFaixa = useCallback(
    (delta: number) => {
      if (faixasComPlacas.length === 0) return
      const atual = indiceFaixa >= 0 ? indiceFaixa : 0
      const proximo = Math.min(Math.max(atual + delta, 0), faixasComPlacas.length - 1)
      setFaixaSelecionada(faixasComPlacas[proximo].arquivo)
      setPlacaSelecionada(null)
      setMarcacaoSelecionada(null)
    },
    [faixasComPlacas, indiceFaixa],
  )

  const placasDaFaixa = useMemo(() => {
    if (!inventario || !faixaAtual) return [] as IcpPlaca[]
    return inventario.placas
      .filter((placa) => sobrepoeFaixa(placa, faixaAtual))
      .sort((a, b) => a.km_inicio - b.km_inicio)
  }, [inventario, faixaAtual])

  const deteccoesDaFaixa = useMemo(() => {
    if (!analise || !faixaAtual) return []
    const componentes = faixasDoItem(faixaAtual)
    if (componentes.length === 1 && componentes[0].arquivo === faixaAtual.arquivo) {
      const imagem = analise.imagens.find((img) => img.arquivo === faixaAtual.arquivo)
      return imagem ? imagem.deteccoes : []
    }
    // Bloco de 20 m: desloca o y de cada detecção (coordenadas da faixa de 5 m)
    // para o espaço do bloco, conforme a posição da faixa dentro dele.
    const spanKm =
      faixaAtual.km_inicio !== null && faixaAtual.km_fim !== null
        ? faixaAtual.km_fim - faixaAtual.km_inicio
        : 0
    const deteccoes: Deteccao[] = []
    for (const componente of componentes) {
      const imagem = analise.imagens.find((img) => img.arquivo === componente.arquivo)
      if (!imagem) continue
      const inicioKm = componente.km_inicio ?? faixaAtual.km_inicio ?? 0
      const offset =
        spanKm > 0
          ? ((inicioKm - (faixaAtual.km_inicio ?? 0)) / spanKm) * faixaAtual.altura_px
          : 0
      for (const det of imagem.deteccoes) {
        if (!det.global_box || det.global_box.length < 4) {
          deteccoes.push(det)
          continue
        }
        const [x1, y1, x2, y2] = det.global_box
        deteccoes.push({ ...det, global_box: [x1, y1 + offset, x2, y2 + offset] })
      }
    }
    return deteccoes
  }, [analise, faixaAtual])

  const juntasGeometria = useMemo(
    () => juntasDoInventario(inventario),
    [inventario],
  )

  const juntasDoItem = useMemo(() => {
    if (!faixaAtual || faixaAtual.km_inicio === null || faixaAtual.km_fim === null) {
      return []
    }
    const inicio = faixaAtual.km_inicio
    const fim = faixaAtual.km_fim
    const span = fim - inicio
    if (span <= 0) return []
    const altura = faixaAtual.altura_px
    const kmParaCanvas = (km: number) => altura - ((km - inicio) / span) * altura
    return juntasGeometria
      .filter((junta) => junta.km >= inicio && junta.km <= fim)
      .map((junta) => {
        const angulo = junta.angulo_graus ?? 0
        const tan = Math.tan((angulo * Math.PI) / 180)
        const x0 = junta.x0 ?? 0
        const x1 = junta.x1 ?? LATERAL_MAX_PX
        // A junta é a reta que passa pelo KM central em x=2048 e inclina com o
        // ângulo do scan; as pontas (lateral x0/x1) definem a linha desenhada.
        const kmLateral = (lateral: number) =>
          junta.km + (lateral - LATERAL_CENTRO_PX) * tan * KM_POR_PX
        return {
          km: junta.km,
          origem: junta.origem,
          x: kmParaCanvas(junta.km),
          xInicio: kmParaCanvas(kmLateral(x0)),
          xFim: kmParaCanvas(kmLateral(x1)),
          yInicio: x0,
          yFim: x1,
        }
      })
  }, [juntasGeometria, faixaAtual])

  const poligonosPlacas = useMemo(() => {
    if (!faixaAtual) return [] as { placa: IcpPlaca; pontos: PontoCanvas[] }[]
    return placasDaFaixa
      .map((placa) => ({ placa, pontos: poligonoNaFaixa(placa, faixaAtual) }))
      .filter(
        (item): item is { placa: IcpPlaca; pontos: PontoCanvas[] } => item.pontos !== null,
      )
  }, [faixaAtual, placasDaFaixa])

  /**
   * Bbox (em coordenadas do SVG da visão padrão) de cada placa da imagem
   * atual. Serve para desenhar a caixa sobre a imagem normal e converter para
   * o referencial normalizado do recorte/bbox da placa.
   */
  const boxesPorPlaca = useMemo(() => {
    const mapa = new Map<string, SvgBox>()
    for (const { placa, pontos } of poligonosPlacas) {
      if (pontos.length === 0) continue
      const xs = pontos.map((ponto) => ponto.x)
      const ys = pontos.map((ponto) => ponto.y)
      const minX = Math.min(...xs)
      const maxX = Math.max(...xs)
      const minY = Math.min(...ys)
      const maxY = Math.max(...ys)
      if (maxX - minX <= 0 || maxY - minY <= 0) continue
      mapa.set(placa.id, { minX, maxX, minY, maxY })
    }
    return mapa
  }, [poligonosPlacas])

  const placaNoPonto = useCallback(
    (x: number, y: number): string | null => {
      for (const [id, box] of boxesPorPlaca) {
        if (x >= box.minX && x <= box.maxX && y >= box.minY && y <= box.maxY) {
          return id
        }
      }
      return null
    },
    [boxesPorPlaca],
  )

  // Amostras do inventário sem resultado persistido aparecem como ICP 100
  // (sem incidência de defeito). Só mescla quando os resultados persistidos são
  // do próprio inventário (ou não há resultados), para não duplicar quando a
  // origem é uma ficha importada (ids ICP_n).
  const resultadosExibidos = useMemo(() => {
    const amostras = inventario?.amostras ?? []
    if (amostras.length === 0) return resultados
    const idsInventario = new Set(amostras.map((a) => a.id))
    const resultadosSaoDoInventario =
      resultados.length === 0 ||
      resultados.every((r) => !r.amostra || idsInventario.has(r.amostra))
    if (!resultadosSaoDoInventario) return resultados
    const presentes = new Set(resultados.map((r) => r.amostra))
    const sinteticos: IcpResultado[] = amostras
      .filter((a) => a.n_placas > 0 && !presentes.has(a.id))
      .map((a) => ({
        amostra: a.id,
        rodovia: null,
        km: null,
        km_inicial: a.km_inicio,
        km_final: a.km_fim,
        km_informado: true,
        local: null,
        pedagio: null,
        faixa: null,
        data: null,
        operador: null,
        total_placas: a.n_placas,
        defeitos: [],
        vdt: 0,
        q: 0,
        vdc: 0,
        icp: 100,
        conceito: 'Excelente',
        norma: inventario?.norma ?? 'DNIT 062/2004-PRO',
      }))
    if (sinteticos.length === 0) return resultados
    return [...resultados, ...sinteticos].sort((a, b) =>
      a.amostra.localeCompare(b.amostra),
    )
  }, [resultados, inventario])

  const resumo = useMemo(() => {
    if (resultadosExibidos.length === 0) return null
    const icps = resultadosExibidos.map((r) => r.icp ?? r.valor ?? 0)
    const media = icps.reduce((acc, v) => acc + v, 0) / icps.length
    const conceitos = new Map<string, number>()
    resultadosExibidos.forEach((r) => {
      conceitos.set(r.conceito, (conceitos.get(r.conceito) ?? 0) + 1)
    })
    return {
      total: resultadosExibidos.length,
      media,
      melhor: Math.max(...icps),
      pior: Math.min(...icps),
      conceitos: Array.from(conceitos.entries()).sort((a, b) => b[1] - a[1]),
    }
  }, [resultadosExibidos])

  const amostrasSemPlacas = useMemo(
    () => (inventario?.amostras ?? []).filter((amostra) => amostra.n_placas === 0),
    [inventario],
  )

  const desenharCanvas = useCallback(() => {
    const canvas = canvasRef.current
    const img = imgRef.current
    if (!canvas || !img || !img.complete || img.naturalWidth === 0) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    canvas.width = img.naturalHeight
    canvas.height = img.naturalWidth
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.save()
    ctx.translate(canvas.width, 0)
    ctx.rotate(Math.PI / 2)
    ctx.drawImage(img, 0, 0, img.naturalWidth, img.naturalHeight)
    ctx.restore()
  }, [])

  useEffect(() => {
    if (!faixaAtual || !viagemNome.trim()) {
      setCarregandoImagem(false)
      return
    }
    const url = getImagemUrl(viagemNome.trim(), itemDaFaixa(faixaAtual), 1024, 60)
    const cacheada = imgCacheRef.current.get(url)
    const img = cacheada ?? new Image()
    let cancelado = false
    const concluir = () => {
      if (cancelado) return
      setImgSize({ w: img.naturalWidth, h: img.naturalHeight })
      desenharCanvas()
      setCarregandoImagem(false)
    }
    if (!cacheada) {
      setCarregandoImagem(true)
      img.crossOrigin = 'anonymous'
      img.src = url
      imgCacheRef.current.set(url, img)
    }
    imgRef.current = img
    if (img.complete) {
      if (img.naturalWidth > 0) concluir()
      else setCarregandoImagem(false)
    } else {
      setCarregandoImagem(true)
      img.onload = concluir
      img.onerror = () => {
        if (!cancelado) setCarregandoImagem(false)
      }
    }
    return () => {
      cancelado = true
    }
  }, [faixaAtual, viagemNome, desenharCanvas])

  useEffect(() => {
    desenharCanvas()
  }, [desenharCanvas, zoom])

  const atualizarViewport = useCallback(() => {
    const el = shellRef.current
    if (!el) return
    setViewport((atual) =>
      atual.left === el.scrollLeft &&
      atual.top === el.scrollTop &&
      atual.width === el.clientWidth &&
      atual.height === el.clientHeight
        ? atual
        : {
            left: el.scrollLeft,
            top: el.scrollTop,
            width: el.clientWidth,
            height: el.clientHeight,
          },
    )
  }, [])

  useEffect(() => {
    const el = shellRef.current
    const agendar = () => window.requestAnimationFrame(atualizarViewport)
    agendar()
    window.addEventListener('resize', agendar)
    const observador =
      typeof ResizeObserver !== 'undefined' && el ? new ResizeObserver(agendar) : null
    if (el && observador) observador.observe(el)
    return () => {
      window.removeEventListener('resize', agendar)
      observador?.disconnect()
    }
  }, [atualizarViewport, faixaAtual, zoom, modoVisao])

  // Tiles apenas da viewport, pedidos quando há zoom (alta resolução sob demanda).
  const tilesVisiveis = useMemo(() => {
    if (zoom < ZOOM_TILES || !faixaAtual || !viewport.width || !viagemNome.trim()) {
      return [] as { x: number; y: number; tamanho: number; url: string }[]
    }
    const altura = faixaAtual.altura_px
    if (!altura) return []
    const escala = (viewport.width / altura) * (zoom / 100)
    if (escala <= 0) return []
    const margem = TILE_SIZE
    const x0 = Math.max(0, viewport.left / escala - margem)
    const x1 = Math.min(altura, (viewport.left + viewport.width) / escala + margem)
    const y0 = Math.max(0, viewport.top / escala - margem)
    const y1 = Math.min(4096, (viewport.top + viewport.height) / escala + margem)
    const item = itemDaFaixa(faixaAtual)
    const tiles: { x: number; y: number; tamanho: number; url: string }[] = []
    for (let x = Math.floor(x0 / TILE_SIZE) * TILE_SIZE; x < x1; x += TILE_SIZE) {
      for (let y = Math.floor(y0 / TILE_SIZE) * TILE_SIZE; y < y1; y += TILE_SIZE) {
        tiles.push({
          x,
          y,
          tamanho: TILE_SIZE,
          url: getTileUrl(viagemNome.trim(), item, x, y, TILE_SIZE, 85),
        })
      }
    }
    return tiles
  }, [zoom, faixaAtual, viewport, viagemNome])

  useEffect(() => {
    // Troca de item invalida os tiles em cache (URLs têm KM/arquivo, mas evita
    // acumular imagens antigas e garante que só o item atual seja redesenhado).
    tileCacheRef.current.clear()
    setTileVersion((v) => v + 1)
  }, [faixaAtual])

  useEffect(() => {
    const canvas = tileCanvasRef.current
    const altura = faixaAtual?.altura_px ?? 0
    if (!canvas || !altura) return
    // O backing acompanha o zoom (até a resolução nativa da fonte), então ampliar
    // revela mais detalhe em vez de esticar um bitmap de resolução fixa.
    const dpr = typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1
    const alvo = viewport.width > 0 ? Math.round(viewport.width * dpr * (zoom / 100)) : altura
    const larguraBacking = Math.max(1, Math.min(altura, MAX_TILE_BACKING, alvo))
    const alturaBacking = Math.max(1, Math.round((larguraBacking * 4096) / altura))
    if (canvas.width !== larguraBacking) canvas.width = larguraBacking
    if (canvas.height !== alturaBacking) canvas.height = alturaBacking
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    if (zoom < ZOOM_TILES) return
    const escalaX = canvas.width / altura
    const escalaY = canvas.height / 4096
    tilesVisiveis.forEach((tile) => {
      let img = tileCacheRef.current.get(tile.url)
      if (!img) {
        img = new Image()
        img.crossOrigin = 'anonymous'
        img.src = tile.url
        img.onload = () => setTileVersion((v) => v + 1)
        tileCacheRef.current.set(tile.url, img)
      }
      if (img.complete && img.naturalWidth > 0) {
        ctx.drawImage(
          img,
          tile.x * escalaX,
          tile.y * escalaY,
          tile.tamanho * escalaX,
          tile.tamanho * escalaY,
        )
      }
    })
  }, [tilesVisiveis, zoom, faixaAtual, tileVersion, viewport])

  useEffect(() => {
    if (faixasComPlacas.length === 0) {
      setFaixaSelecionada('')
      return
    }
    if (!faixasComPlacas.some((f) => f.arquivo === faixaSelecionada)) {
      setFaixaSelecionada(faixasComPlacas[0].arquivo)
    }
  }, [faixasComPlacas, faixaSelecionada])

  const carregar = useCallback(async (nome: string) => {
    const limpo = nome.trim()
    if (!limpo) {
      setErro('Informe o nome da viagem.')
      return
    }
    setCarregando(true)
    setErro('')
    setAviso('')
    setMensagemImport('')
    try {
      const [lista, faixasViagem] = await Promise.all([
        listarIcp(limpo),
        listarFaixas(limpo).catch(() => [] as FaixaInfo[]),
      ])
      setResultados(lista)
      setFaixas(faixasViagem)

      const [inv, analiseViagem, marcacoesViagem, laudoViagem, premarcacoesViagem] = await Promise.all([
        obterPlacasIcp(limpo).catch((err: unknown) => {
          if (statusErro(err) === 404) return null
          throw err
        }),
        carregarAnalise(limpo).catch(() => null),
        listarMarcacoesIcp(limpo).catch(() => [] as IcpMarcacao[]),
        obterLaudoIcp(limpo).catch(() => null),
        listarPremarcacoesIcp(limpo).catch(() => ({ premarcacoes: [], registros: [] })),
      ])
      setInventario(inv)
      setAnalise(analiseViagem)
      setMarcacoes(marcacoesViagem)
      setLaudo(laudoViagem)
      setPremarcacoes(premarcacoesViagem.premarcacoes ?? [])
      setPremarcacoesRegistros(premarcacoesViagem.registros ?? [])
      if (lista.length === 0 && !(inv && (inv.amostras?.length ?? 0) > 0)) {
        // Sem resultados e sem inventário não há como montar as amostras; com
        // inventário, as amostras sem defeito já aparecem como ICP 100.
        setAviso('Nenhum resultado de ICP persistido. Importe a ficha de inspeção para calcular.')
      }
    } catch (err: unknown) {
      setErro(mensagemErro(err))
    } finally {
      setCarregando(false)
    }
  }, [])

  const recarregarRevisao = useCallback(async (nome: string) => {
    const [prem, marc, lista] = await Promise.all([
      listarPremarcacoesIcp(nome).catch(() => ({ premarcacoes: [], registros: [] })),
      listarMarcacoesIcp(nome).catch(() => [] as IcpMarcacao[]),
      listarIcp(nome).catch(() => [] as IcpResultado[]),
    ])
    setPremarcacoes(prem.premarcacoes ?? [])
    setPremarcacoesRegistros(prem.registros ?? [])
    setMarcacoes(marc)
    setResultados(lista)
  }, [])

  const revisarPremarcacao = useCallback(async (id: string, acao: 'confirmar' | 'descartar') => {
    const nome = viagemNome.trim()
    if (!nome) return
    setRevisandoPremarcacao(id)
    setErroMarcacao('')
    try {
      if (acao === 'confirmar') await confirmarPremarcacaoIcp(nome, id)
      else await descartarPremarcacaoIcp(nome, id)
      await recarregarRevisao(nome)
    } catch (err: unknown) {
      setErroMarcacao(mensagemErro(err))
    } finally {
      setRevisandoPremarcacao(null)
    }
  }, [viagemNome, recarregarRevisao])

  const editarPremarcacao = useCallback(async (id: string, payload: { tipo?: number; severidade?: string }) => {
    const nome = viagemNome.trim()
    if (!nome) return
    try {
      await atualizarPremarcacaoIcp(nome, id, payload)
      await recarregarRevisao(nome)
    } catch (err: unknown) {
      setErroMarcacao(mensagemErro(err))
    }
  }, [viagemNome, recarregarRevisao])

  const aoImportar = useCallback(async (file: File) => {
    const nome = viagemNome.trim()
    if (!nome) {
      setErro('Informe o nome da viagem antes de importar a ficha.')
      return
    }
    setImportando(true)
    setErro('')
    setAviso('')
    setMensagemImport('')
    try {
      const resposta = await importarFichaIcp(nome, file)
      setResultados(resposta.resultados)
      setMensagemImport(
        `Ficha "${resposta.arquivo}" importada: ${resposta.total_amostras} amostras calculadas.`,
      )
      const inv = await obterPlacasIcp(nome).catch(() => null)
      setInventario(inv)
      setLaudo(await obterLaudoIcp(nome).catch(() => null))
    } catch (err: unknown) {
      setErro(mensagemErro(err))
    } finally {
      setImportando(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }, [viagemNome])

  const aoExportar = useCallback(async () => {
    const nome = viagemNome.trim()
    if (!nome) return
    setExportando(true)
    setErro('')
    try {
      const resposta = await fetch(getIcpExportUrl(nome))
      if (!resposta.ok) {
        throw new Error(await resposta.text())
      }
      const blob = await resposta.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `icp_${nome}.xlsx`
      link.click()
      URL.revokeObjectURL(url)
    } catch (err: unknown) {
      setErro(err instanceof Error ? err.message : 'Erro ao exportar o laudo do ICP.')
    } finally {
      setExportando(false)
    }
  }, [viagemNome])

  const aoExportarLaudo = useCallback(async () => {
    const nome = viagemNome.trim()
    if (!nome) return
    setExportando(true)
    setErro('')
    try {
      const resposta = await fetch(getIcpLaudoPdfUrl(nome))
      if (!resposta.ok) {
        throw new Error(await resposta.text())
      }
      const blob = await resposta.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `laudo_icp_${nome}.pdf`
      link.click()
      URL.revokeObjectURL(url)
    } catch (err: unknown) {
      setErro(err instanceof Error ? err.message : 'Erro ao exportar o laudo do ICP.')
    } finally {
      setExportando(false)
    }
  }, [viagemNome])

  const laudoSecoes = useMemo(
    () => [
      { chave: 'defeitos', rotulo: 'Defeitos' },
      { chave: 'juntas_selante', rotulo: 'Juntas e selante' },
      { chave: 'defeitos_atipicos', rotulo: 'Defeitos atípicos' },
      { chave: 'assentamentos', rotulo: 'Assentamentos' },
      { chave: 'buracos', rotulo: 'Buracos' },
      { chave: 'criticas', rotulo: 'ICP ≤ 40' },
    ],
    [],
  )

  const laudoItens = useMemo(() => {
    if (!laudo) return [] as IcpLaudoItem[]
    const amostrasCriticas = new Set(laudo.amostras_criticas.map((item) => item.amostra))
    let itens: IcpLaudoItem[] =
      secaoLaudo === 'defeitos' ? laudo.defeitos
      : secaoLaudo === 'criticas' ? laudo.amostras_criticas.map((item) => ({
          amostra: item.amostra,
          rodovia: item.rodovia,
          km: null,
          km_inicial: item.km_inicial,
          km_final: item.km_final,
          faixa: item.faixa,
          icp: item.icp,
          conceito: item.conceito,
        } as IcpLaudoItem & { icp: number; conceito: string | null }))
      : laudo.secoes[secaoLaudo as keyof IcpLaudo['secoes']]?.itens ?? []
    if (apenasCriticos && secaoLaudo !== 'criticas') {
      itens = itens.filter(
        (item) => item.critico || amostrasCriticas.has(item.amostra),
      )
    }
    return itens
  }, [laudo, secaoLaudo, apenasCriticos])

  const alternarDetalhe = useCallback((amostra: string) => {
    setExpandidos((atual) => {
      const proximo = new Set(atual)
      if (proximo.has(amostra)) proximo.delete(amostra)
      else proximo.add(amostra)
      return proximo
    })
  }, [])

  const abrirPlaca = useCallback((id: string) => {
    setPlacaSelecionada(id)
    setArrasto(null)
    setModoDesenho(false)
    const local = inventario?.placas.find((placa) => placa.id === id)
    if (local) {
      // Em bloco/inspeção os itens são janelas contíguas (lote_20m/intervalo_N),
      // não a faixa de 5 m da placa. Se a placa já está no item selecionado, não
      // mexe na navegação; senão vai para o item do modo atual que a contém.
      const atual = faixasComPlacas.find((faixa) => faixa.arquivo === faixaSelecionada)
      if (!atual || !sobrepoeFaixa(local, atual)) {
        const alvo =
          faixasComPlacas.find((faixa) => faixa.arquivo === local.faixa) ??
          faixasComPlacas.find((faixa) => sobrepoeFaixa(local, faixa))
        if (alvo) setFaixaSelecionada(alvo.arquivo)
      }
    }
  }, [inventario, faixasComPlacas, faixaSelecionada])

  const marcacoesAtivas = useMemo(
    () => marcacoes.filter((item) => item.ativo !== false),
    [marcacoes],
  )

  const premarcacoesPendentes = useMemo(
    () =>
      [...premarcacoes, ...premarcacoesRegistros].filter(
        (item) => item.status === 'pendente',
      ),
    [premarcacoes, premarcacoesRegistros],
  )

  const marcacoesNaImagem = useMemo(() => {
    const ids = new Set(placasDaFaixa.map((placa) => placa.id))
    return marcacoesAtivas.filter((item) => ids.has(item.placa_id))
  }, [marcacoesAtivas, placasDaFaixa])

  const marcacaoAtual = useMemo(
    () => marcacoesAtivas.find((item) => item.id === marcacaoSelecionada) ?? null,
    [marcacoesAtivas, marcacaoSelecionada],
  )

  const amostraAtual =
    marcacaoAtual?.amostra
    ?? placasDaFaixa.find((placa) => placa.id === placaSelecionada)?.amostra_id
    ?? null

  const resultadoAmostra = useMemo(
    () =>
      amostraAtual
        ? resultadosExibidos.find((item) => item.amostra === amostraAtual) ?? null
        : null,
    [resultadosExibidos, amostraAtual],
  )

  const atualizarResultadoAmostra = useCallback((resultado: IcpResultado) => {
    setResultados((atuais) => {
      const indice = atuais.findIndex((item) => item.amostra === resultado.amostra)
      if (indice === -1) return [...atuais, resultado]
      const copia = [...atuais]
      copia[indice] = resultado
      return copia
    })
  }, [])

  const mesclarMarcacoes = useCallback((amostra: string, lista: IcpMarcacao[]) => {
    setMarcacoes((atuais) => [
      ...atuais.filter((item) => item.amostra !== amostra),
      ...lista,
    ])
  }, [])

  const resetGeometria = useCallback(() => {
    setGeoFissuras('')
    setGeoAbertura('')
    setGeoDegrau('')
    setGeoTratada(false)
    setGeoEscamacao('')
    setGeoPedacos('')
    setGeoSevMaioria('B')
  }, [])

  const aplicarGeometria = useCallback((marcacao: IcpMarcacao) => {
    const geo = (marcacao.geometria ?? {}) as Record<string, unknown>
    const texto = (valor: unknown) =>
      valor === null || valor === undefined ? '' : String(valor)
    setNovoTipo(String(marcacao.tipo))
    setNovaSeveridade(
      marcacao.severidade && marcacao.severidade !== 'U' ? marcacao.severidade : 'A',
    )
    setGeoFissuras(texto(geo.fissuras_area))
    setGeoAbertura(texto(geo.abertura_mm))
    setGeoDegrau(texto(geo.degrau_mm))
    setGeoTratada(Boolean(geo.tratada))
    setGeoEscamacao(texto(geo.percentual_escamacao))
    setGeoPedacos(texto(geo.pedacos))
    setGeoSevMaioria(
      typeof geo.severidade_maioria === 'string' ? geo.severidade_maioria : 'B',
    )
  }, [])

  const selecionarMarcacao = useCallback(
    (marcacao: IcpMarcacao) => {
      setMarcacaoSelecionada(marcacao.id)
      setErroMarcacao('')
      setModoDesenho(false)
      aplicarGeometria(marcacao)
      abrirPlaca(marcacao.placa_id)
    },
    [aplicarGeometria, abrirPlaca],
  )

  const deselecionar = useCallback(() => {
    setMarcacaoSelecionada(null)
    setErroMarcacao('')
    resetGeometria()
  }, [resetGeometria])

  const montarGeometria = useCallback((): Record<string, unknown> | undefined => {
    const numero = (valor: string): number | undefined =>
      valor.trim() === '' ? undefined : Number(valor)
    if (tipoSelecionado === 2) {
      const fissuras = numero(geoFissuras)
      return fissuras === undefined ? undefined : { fissuras_area: fissuras }
    }
    if (tipoSelecionado === 7) {
      const abertura = numero(geoAbertura)
      if (abertura === undefined) return undefined
      return { abertura_mm: abertura, degrau_mm: numero(geoDegrau) ?? 0, tratada: geoTratada }
    }
    if (tipoSelecionado === 14) {
      const escamacao = numero(geoEscamacao)
      return escamacao === undefined ? undefined : { percentual_escamacao: escamacao }
    }
    if (tipoSelecionado === 3 || tipoSelecionado === 12) {
      const pedacos = numero(geoPedacos)
      return pedacos === undefined
        ? undefined
        : { pedacos, severidade_maioria: geoSevMaioria }
    }
    return undefined
  }, [
    tipoSelecionado,
    geoFissuras,
    geoAbertura,
    geoDegrau,
    geoTratada,
    geoEscamacao,
    geoPedacos,
    geoSevMaioria,
  ])

  /** Desenhar já cria o objeto com o rótulo ativo (tipo/severidade), estilo CVAT. */
  const criarCaixa = useCallback(
    async (placa: string, forma: IcpForma) => {
      const nome = viagemNome.trim()
      if (!nome) {
        setErroMarcacao('Informe a viagem.')
        return
      }
      setSalvandoMarcacao(true)
      setErroMarcacao('')
      let severidade: string
      if (exigeSeveridade) {
        severidade = novaSeveridade
      } else if (TIPOS_AUTO.has(tipoSelecionado)) {
        const existente = marcacoesAtivas.find(
          (item) => item.placa_id === placa && item.tipo === tipoSelecionado,
        )
        severidade =
          existente && existente.severidade !== 'U' ? existente.severidade : 'M'
      } else {
        severidade = 'U'
      }
      try {
        const resposta = await criarMarcacaoIcp(nome, {
          placa_id: placa,
          tipo: tipoSelecionado,
          severidade,
          formas: [forma],
        })
        mesclarMarcacoes(resposta.resultado.amostra, resposta.marcacoes)
        atualizarResultadoAmostra(resposta.resultado)
        if (resposta.marcacao) {
          setMarcacaoSelecionada(resposta.marcacao.id)
          aplicarGeometria(resposta.marcacao)
        }
      } catch (err: unknown) {
        setErroMarcacao(mensagemErro(err))
      } finally {
        setSalvandoMarcacao(false)
      }
    },
    [
      viagemNome,
      exigeSeveridade,
      novaSeveridade,
      tipoSelecionado,
      marcacoesAtivas,
      mesclarMarcacoes,
      atualizarResultadoAmostra,
      aplicarGeometria,
    ],
  )

  const atualizarObjeto = useCallback(async () => {
    const nome = viagemNome.trim()
    if (!nome || !marcacaoAtual) return
    setSalvandoMarcacao(true)
    setErroMarcacao('')
    const geometria = montarGeometria()
    const severidade = exigeSeveridade
      ? novaSeveridade
      : geometria
        ? 'U'
        : novaSeveridade
    try {
      const resposta = await atualizarMarcacaoIcp(nome, marcacaoAtual.id, {
        tipo: tipoSelecionado,
        severidade,
        ...(geometria ? { geometria } : {}),
      })
      mesclarMarcacoes(resposta.resultado.amostra, resposta.marcacoes)
      atualizarResultadoAmostra(resposta.resultado)
      aplicarGeometria(resposta.marcacao)
    } catch (err: unknown) {
      setErroMarcacao(mensagemErro(err))
    } finally {
      setSalvandoMarcacao(false)
    }
  }, [
    viagemNome,
    marcacaoAtual,
    tipoSelecionado,
    exigeSeveridade,
    novaSeveridade,
    montarGeometria,
    mesclarMarcacoes,
    atualizarResultadoAmostra,
    aplicarGeometria,
  ])

  const aoRemoverMarcacao = useCallback(async (marcacaoId: string) => {
    const nome = viagemNome.trim()
    if (!nome) return
    setErroMarcacao('')
    try {
      const resposta = await removerMarcacaoIcp(nome, marcacaoId)
      mesclarMarcacoes(resposta.resultado.amostra, resposta.marcacoes)
      atualizarResultadoAmostra(resposta.resultado)
      if (marcacaoSelecionada === marcacaoId) {
        setMarcacaoSelecionada(null)
        resetGeometria()
      }
    } catch (err: unknown) {
      setErroMarcacao(mensagemErro(err))
    }
  }, [
    viagemNome,
    marcacaoSelecionada,
    mesclarMarcacoes,
    atualizarResultadoAmostra,
    resetGeometria,
  ])

  const formasNaImagem = useMemo(
    () =>
      marcacoesNaImagem.flatMap((marcacao) => {
        const box = boxesPorPlaca.get(marcacao.placa_id)
        if (!box) return []
        return (marcacao.formas ?? []).map((forma, indice) => ({
          marcacao,
          forma,
          indice,
          rect: formaParaSvg(forma, box),
        }))
      }),
    [marcacoesNaImagem, boxesPorPlaca],
  )

  const pontoSvg = (
    event: { clientX: number; clientY: number },
  ): { x: number; y: number } | null => {
    const svg = svgRef.current
    if (!svg) return null
    const ctm = svg.getScreenCTM()
    if (!ctm) return null
    const ponto = svg.createSVGPoint()
    ponto.x = event.clientX
    ponto.y = event.clientY
    const local = ponto.matrixTransform(ctm.inverse())
    return { x: local.x, y: local.y }
  }

  const aoIniciarDesenho = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!modoDesenho || salvandoMarcacao) return
    event.preventDefault()
    event.stopPropagation()
    const ponto = pontoSvg(event)
    if (!ponto) return
    const placa = placaNoPonto(ponto.x, ponto.y)
    if (!placa) {
      setErroMarcacao('Desenhe a caixa sobre uma placa.')
      return
    }
    setErroMarcacao('')
    setPlacaSelecionada(placa)
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setArrasto({ x0: ponto.x, y0: ponto.y, x1: ponto.x, y1: ponto.y, placa })
  }

  const aoMoverDesenho = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!arrasto) return
    const ponto = pontoSvg(event)
    if (!ponto) return
    setArrasto({ ...arrasto, x1: ponto.x, y1: ponto.y })
  }

  const aoFinalizarDesenho = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!arrasto) return
    const ponto = pontoSvg(event)
    const placa = arrasto.placa
    setArrasto(null)
    const box = boxesPorPlaca.get(placa)
    if (!ponto || !box) return
    const retangulo = {
      x0: Math.min(arrasto.x0, ponto.x),
      y0: Math.min(arrasto.y0, ponto.y),
      x1: Math.max(arrasto.x0, ponto.x),
      y1: Math.max(arrasto.y0, ponto.y),
    }
    const forma = svgParaForma(retangulo, box)
    if (forma.w < 0.01 || forma.h < 0.01) return
    void criarCaixa(placa, forma)
  }

  const aoRemoverForma = useCallback(async (marcacao: IcpMarcacao, indice: number) => {
    const nome = viagemNome.trim()
    if (!nome) return
    setErroMarcacao('')
    const restantes = (marcacao.formas ?? []).filter((_, i) => i !== indice)
    try {
      // Sem caixas o objeto deixa de existir (estilo CVAT: objeto = forma).
      const resposta =
        restantes.length === 0
          ? await removerMarcacaoIcp(nome, marcacao.id)
          : await atualizarMarcacaoIcp(nome, marcacao.id, { formas: restantes })
      mesclarMarcacoes(marcacao.amostra, resposta.marcacoes)
      atualizarResultadoAmostra(resposta.resultado)
      if (restantes.length === 0 && marcacaoSelecionada === marcacao.id) {
        setMarcacaoSelecionada(null)
        resetGeometria()
      }
    } catch (err: unknown) {
      setErroMarcacao(mensagemErro(err))
    }
  }, [
    viagemNome,
    marcacaoSelecionada,
    mesclarMarcacoes,
    atualizarResultadoAmostra,
    resetGeometria,
  ])

  const atualizarEdicao = useCallback(
    (clientX: number, clientY: number) => {
      const drag = dragFormaRef.current
      if (!drag) return
      const ponto = pontoSvg({ clientX, clientY })
      const box = boxesPorPlaca.get(drag.placaId)
      if (!ponto || !box) return
      const base = drag.rectInicial
      const MIN = 12
      let next: Retangulo
      if (drag.action === 'move') {
        const dx = ponto.x - drag.startX
        const dy = ponto.y - drag.startY
        const x = Math.min(Math.max(base.x + dx, box.minX), box.maxX - base.width)
        const y = Math.min(Math.max(base.y + dy, box.minY), box.maxY - base.height)
        next = { x, y, width: base.width, height: base.height }
      } else {
        const px = Math.min(Math.max(ponto.x, box.minX), box.maxX)
        const py = Math.min(Math.max(ponto.y, box.minY), box.maxY)
        let x0 = base.x
        let y0 = base.y
        let x1 = base.x + base.width
        let y1 = base.y + base.height
        const handle = drag.handle ?? 'se'
        if (handle.includes('w')) x0 = Math.min(px, x1 - MIN)
        if (handle.includes('e')) x1 = Math.max(px, x0 + MIN)
        if (handle.startsWith('n')) y0 = Math.min(py, y1 - MIN)
        if (handle.startsWith('s')) y1 = Math.max(py, y0 + MIN)
        next = { x: x0, y: y0, width: x1 - x0, height: y1 - y0 }
      }
      const edicao = { marcacaoId: drag.marcacaoId, indice: drag.indice, rect: next }
      edicaoRef.current = edicao
      setEdicaoForma(edicao)
    },
    [pontoSvg, boxesPorPlaca],
  )

  const finalizarEdicao = useCallback(() => {
    if (dragListenersRef.current) {
      window.removeEventListener('pointermove', dragListenersRef.current.move)
      window.removeEventListener('pointerup', dragListenersRef.current.up)
      window.removeEventListener('pointercancel', dragListenersRef.current.up)
      dragListenersRef.current = null
    }
    const drag = dragFormaRef.current
    const edicao = edicaoRef.current
    dragFormaRef.current = null
    edicaoRef.current = null
    setEdicaoForma(null)
    if (!drag || !edicao) return
    const box = boxesPorPlaca.get(drag.placaId)
    if (!box) return
    const { x, y, width, height } = edicao.rect
    const forma = svgParaForma({ x0: x, y0: y, x1: x + width, y1: y + height }, box)
    const original = drag.formasOriginais[drag.indice]
    if (!original) return
    if (
      Math.abs(forma.x - original.x) < 0.001 &&
      Math.abs(forma.y - original.y) < 0.001 &&
      Math.abs(forma.w - original.w) < 0.001 &&
      Math.abs(forma.h - original.h) < 0.001
    ) {
      return
    }
    const mudou = drag.formasOriginais.map((item, i) => (i === drag.indice ? forma : item))
    setMarcacoes((atuais) =>
      atuais.map((item) =>
        item.id === drag.marcacaoId ? { ...item, formas: mudou } : item,
      ),
    )
    const nome = viagemNome.trim()
    if (!nome) return
    setSalvandoMarcacao(true)
    setErroMarcacao('')
    atualizarMarcacaoIcp(nome, drag.marcacaoId, { formas: mudou })
      .then((resposta) => {
        mesclarMarcacoes(resposta.resultado.amostra, resposta.marcacoes)
        atualizarResultadoAmostra(resposta.resultado)
      })
      .catch((err: unknown) => {
        setErroMarcacao(mensagemErro(err))
        setMarcacoes((atuais) =>
          atuais.map((item) =>
            item.id === drag.marcacaoId
              ? { ...item, formas: drag.formasOriginais }
              : item,
          ),
        )
      })
      .finally(() => setSalvandoMarcacao(false))
  }, [
    boxesPorPlaca,
    viagemNome,
    mesclarMarcacoes,
    atualizarResultadoAmostra,
  ])

  const aoIniciarEdicao = useCallback(
    (
      event: ReactPointerEvent<SVGElement>,
      marcacao: IcpMarcacao,
      indice: number,
      action: 'move' | 'resize',
      handle?: 'nw' | 'ne' | 'sw' | 'se',
    ) => {
      if (modoDesenho || salvandoMarcacao) return
      event.stopPropagation()
      if (event.button !== 0) return
      const ponto = pontoSvg(event)
      const box = boxesPorPlaca.get(marcacao.placa_id)
      const forma = (marcacao.formas ?? [])[indice]
      if (!ponto || !box || !forma) return
      setMarcacaoSelecionada(marcacao.id)
      setMenuClasse(null)
      setErroMarcacao('')
      aplicarGeometria(marcacao)
      const rectInicial = formaParaSvg(forma, box)
      dragFormaRef.current = {
        marcacaoId: marcacao.id,
        placaId: marcacao.placa_id,
        indice,
        action,
        handle,
        startX: ponto.x,
        startY: ponto.y,
        rectInicial,
        formasOriginais: [...(marcacao.formas ?? [])],
      }
      const edicao = { marcacaoId: marcacao.id, indice, rect: rectInicial }
      edicaoRef.current = edicao
      setEdicaoForma(edicao)
      const mover = (ev: globalThis.PointerEvent) =>
        atualizarEdicao(ev.clientX, ev.clientY)
      const parar = () => finalizarEdicao()
      dragListenersRef.current = { move: mover, up: parar }
      window.addEventListener('pointermove', mover)
      window.addEventListener('pointerup', parar)
      window.addEventListener('pointercancel', parar)
    },
    [
      modoDesenho,
      salvandoMarcacao,
      pontoSvg,
      boxesPorPlaca,
      aplicarGeometria,
      atualizarEdicao,
      finalizarEdicao,
    ],
  )

  const persistirClasse = useCallback(
    async (marcacao: IcpMarcacao, tipo: number, severidade: string) => {
      const nome = viagemNome.trim()
      if (!nome) {
        setErroMarcacao('Informe a viagem.')
        return
      }
      setSalvandoMarcacao(true)
      setErroMarcacao('')
      try {
        const resposta = await atualizarMarcacaoIcp(nome, marcacao.id, {
          tipo,
          severidade,
        })
        mesclarMarcacoes(resposta.resultado.amostra, resposta.marcacoes)
        atualizarResultadoAmostra(resposta.resultado)
        aplicarGeometria(resposta.marcacao)
      } catch (err: unknown) {
        setErroMarcacao(mensagemErro(err))
      } finally {
        setSalvandoMarcacao(false)
      }
    },
    [
      viagemNome,
      mesclarMarcacoes,
      atualizarResultadoAmostra,
      aplicarGeometria,
    ],
  )

  const aoAbrirMenuClasse = useCallback(
    (event: ReactMouseEvent<SVGElement>, marcacao: IcpMarcacao) => {
      event.preventDefault()
      event.stopPropagation()
      if (modoDesenho) return
      setMarcacaoSelecionada(marcacao.id)
      aplicarGeometria(marcacao)
      setMenuClasse({ x: event.clientX, y: event.clientY, marcacaoId: marcacao.id })
    },
    [modoDesenho, aplicarGeometria],
  )

  const aoEscolherClasse = useCallback(
    (tipo: number) => {
      if (!menuClasse) return
      const marcacao = marcacoes.find((item) => item.id === menuClasse.marcacaoId)
      setMenuClasse(null)
      if (!marcacao) return
      const severidade = severidadeParaTipo(tipo, marcacao.severidade)
      setNovoTipo(String(tipo))
      setNovaSeveridade(severidade)
      void persistirClasse(marcacao, tipo, severidade)
    },
    [menuClasse, marcacoes, persistirClasse],
  )

  const zoomRoda = useCallback((event: WheelEvent<HTMLDivElement>) => {
    if (!event.ctrlKey && !event.metaKey) return
    event.preventDefault()
    setZoom((atual) => Math.max(50, Math.min(ZOOM_MAX, atual + (event.deltaY < 0 ? 25 : -25))))
  }, [])

  useEffect(() => {
    const aoTeclar = (event: KeyboardEvent) => {
      const alvo = event.target as HTMLElement | null
      if (alvo && ['INPUT', 'SELECT', 'TEXTAREA'].includes(alvo.tagName)) return
      if (alvo?.isContentEditable) return
      if (event.key === 'n' || event.key === 'N') {
        event.preventDefault()
        setModoDesenho((atual) => !atual)
      } else if (event.key === 'Escape') {
        setModoDesenho(false)
      }
    }
    window.addEventListener('keydown', aoTeclar)
    return () => window.removeEventListener('keydown', aoTeclar)
  }, [])

  return (
    <div className="page">
      <div className="page-header">
        <button className="btn-voltar" onClick={() => setCurrentView('home')}>← Voltar</button>
        <h1>ICP — Pavimento Rígido</h1>
        <p className="page-subtitle">
          Inspeção por amostra conforme DNIT 062/2004-PRO. Importe a ficha, confira o resultado
          e o overlay de placas, e exporte o laudo.
        </p>
      </div>

      <div className="card icp-config-card">
        <div className="icp-config-row">
          <div className="form-group compact icp-viagem-field">
            <label>Viagem</label>
            <input
              type="text"
              value={viagemNome}
              onChange={(e) => setViagemNome(e.target.value)}
              placeholder="Nome da viagem (ex: BR364_Faixa2)"
              onKeyDown={(e) => { if (e.key === 'Enter') carregar(viagemNome) }}
            />
          </div>
          <button className="btn btn-secondary" onClick={() => carregar(viagemNome)} disabled={carregando}>
            {carregando ? 'Carregando...' : 'Carregar'}
          </button>

          <label className={`btn btn-primary ${importando ? 'is-disabled' : ''}`}>
            {importando ? 'Importando...' : '📄 Importar ficha'}
            <input
              type="file"
              ref={fileInputRef}
              accept=".xlsx,.xlsm,.csv"
              hidden
              disabled={importando}
              onChange={(e) => {
                const arquivo = e.target.files?.[0]
                if (arquivo) aoImportar(arquivo)
              }}
            />
          </label>

          <button
            className="btn btn-secondary"
            onClick={aoExportar}
            disabled={resultados.length === 0 || exportando}
          >
            {exportando ? 'Exportando...' : '📊 Exportar planilha'}
          </button>

          <button
            className="btn btn-success"
            onClick={aoExportarLaudo}
            disabled={resultados.length === 0 || exportando}
          >
            {exportando ? 'Exportando...' : '📤 Exportar laudo'}
          </button>
        </div>

        {erro && <p className="icp-erro">{erro}</p>}
        {aviso && <p className="icp-aviso">{aviso}</p>}
        {mensagemImport && <p className="icp-sucesso">{mensagemImport}</p>}
      </div>

      {premarcacoesPendentes.length > 0 && (
        <div className="card" style={{ marginBottom: 16, padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <strong>Pré-marcações automáticas ({premarcacoesPendentes.length} pendentes)</strong>
            <span style={{ fontSize: 12, opacity: 0.7 }}>Revise antes de entrar no ICP</span>
          </div>
          {erroMarcacao && <p className="icp-erro">{erroMarcacao}</p>}
          <div style={{ overflowX: 'auto' }}>
            <table className="icp-tabela">
              <thead>
                <tr>
                  <th>Placa</th>
                  <th>Amostra</th>
                  <th>KM</th>
                  <th>Defeito</th>
                  <th>Confiança</th>
                  <th>Ações</th>
                </tr>
              </thead>
              <tbody>
                {premarcacoesPendentes.map((item) => (
                  <tr key={item.id}>
                    <td>{item.placa_id}</td>
                    <td>{item.amostra_id ?? '-'}</td>
                    <td>{item.km != null ? item.km.toFixed(3) : '-'}</td>
                    <td>
                      {item.tipo === 7 ? (
                        <span style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                          <span>T7 Fissura linear</span>
                          <select
                            value={item.severidade ?? 'B'}
                            onChange={(e) => editarPremarcacao(item.id, { severidade: e.target.value })}
                          >
                            <option value="B">B</option>
                            <option value="M">M</option>
                            <option value="A">A</option>
                          </select>
                          <span style={{ fontSize: 11, opacity: 0.7 }}>
                            {item.geometria?.abertura_mm != null
                              ? `abertura ~${item.geometria.abertura_mm.toFixed(1)} mm`
                              : 'abertura não medida'}
                          </span>
                        </span>
                      ) : item.dedutivel ? (
                        <span style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                          <select
                            value={item.tipo}
                            onChange={(e) => editarPremarcacao(item.id, { tipo: Number(e.target.value) })}
                          >
                            <option value={8}>T8 Grande reparo</option>
                            <option value={9}>T9 Pequeno reparo</option>
                          </select>
                          <select
                            value={item.severidade ?? 'B'}
                            onChange={(e) => editarPremarcacao(item.id, { severidade: e.target.value })}
                          >
                            <option value="B">B</option>
                            <option value="M">M</option>
                            <option value="A">A</option>
                          </select>
                          {item.severidade_pendente && <span title="Severidade sugerida; confirme">*</span>}
                        </span>
                      ) : (
                        <span>T20 Buraco (registro, não dedutível)</span>
                      )}
                    </td>
                    <td>
                      {typeof item.confianca?.classificador === 'number'
                        ? item.confianca.classificador.toFixed(2)
                        : '-'}
                    </td>
                    <td>
                      <span style={{ display: 'flex', gap: 6 }}>
                        <button
                          className="btn btn-success"
                          disabled={revisandoPremarcacao === item.id}
                          onClick={() => revisarPremarcacao(item.id, 'confirmar')}
                        >
                          {revisandoPremarcacao === item.id ? '...' : 'Confirmar'}
                        </button>
                        <button
                          className="btn"
                          disabled={revisandoPremarcacao === item.id}
                          onClick={() => revisarPremarcacao(item.id, 'descartar')}
                        >
                          Descartar
                        </button>
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {resumo && (
        <div className="icp-resumo-grid">
          <div className="card icp-resumo-card">
            <span className="icp-resumo-rotulo">Amostras</span>
            <span className="icp-resumo-valor">{resumo.total}</span>
          </div>
          <div className="card icp-resumo-card">
            <span className="icp-resumo-rotulo">ICP médio</span>
            <span className="icp-resumo-valor">{resumo.media.toFixed(1)}</span>
          </div>
          <div className="card icp-resumo-card">
            <span className="icp-resumo-rotulo">Melhor / Pior</span>
            <span className="icp-resumo-valor">{resumo.melhor.toFixed(1)} / {resumo.pior.toFixed(1)}</span>
          </div>
          <div className="card icp-resumo-card icp-resumo-conceitos">
            <span className="icp-resumo-rotulo">Conceitos</span>
            <div className="icp-conceito-lista">
              {resumo.conceitos.map(([conceito, qtd]) => (
                <span key={conceito} className={`icp-conceito-chip ${classeConceito(conceito)}`}>
                  {conceito}: {qtd}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {resultadosExibidos.length > 0 && (
        <div className="card icp-resultados-card">
          <div className="grid-header">
            <div>
              <h3>Resultado por amostra</h3>
              <p className="description">Clique em uma amostra para ver os defeitos, severidade e VDs.</p>
            </div>
          </div>
          <div className="table-scroll-container">
            <table className="icp-tabela">
              <thead>
                <tr>
                  <th>Amostra</th>
                  <th>Rodovia / KM</th>
                  <th>Faixa</th>
                  <th>Placas</th>
                  <th>Defeitos</th>
                  <th>VDT</th>
                  <th>q</th>
                  <th>VDC</th>
                  <th>ICP</th>
                  <th>Conceito</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {resultadosExibidos.map((item) => {
                  const chave = item.amostra
                  const aberto = expandidos.has(chave)
                  const kmTexto = item.km_informado && item.km_inicial !== null
                    ? `KM ${formatarNumero(item.km_inicial, 3)}`
                    : 'KM não informado'
                  return (
                    <Fragment key={chave}>
                      <tr
                        className={`icp-linha ${aberto ? 'aberta' : ''}`}
                        onClick={() => alternarDetalhe(chave)}
                      >
                        <td className="icp-amostra">{item.amostra}</td>
                        <td>{item.rodovia ? `${item.rodovia} · ` : ''}{kmTexto}</td>
                        <td>{item.faixa ?? '—'}</td>
                        <td>{formatarNumero(item.total_placas, 0)}</td>
                        <td>{item.defeitos.length}</td>
                        <td>{formatarNumero(item.vdt, 2)}</td>
                        <td>{item.q}</td>
                        <td>{formatarNumero(item.vdc, 2)}</td>
                        <td className="icp-valor">{formatarNumero(item.icp, 2)}</td>
                        <td>
                          <span className={`icp-conceito-chip ${classeConceito(item.conceito)}`}>
                            {item.conceito}
                          </span>
                        </td>
                        <td className="icp-expandir">{aberto ? '▾' : '▸'}</td>
                      </tr>
                      {aberto && (
                        <tr className="icp-detalhe-linha">
                          <td colSpan={11}>
                            {item.defeitos.length === 0 ? (
                              <p className="icp-detalhe-vazio">
                                Amostra sem defeitos registrados — ICP {formatarNumero(item.icp, 2)}.
                              </p>
                            ) : (
                              <table className="icp-tabela icp-tabela-defeitos">
                                <thead>
                                  <tr>
                                    <th>Tipo</th>
                                    <th>Defeito</th>
                                    <th>Severidade</th>
                                    <th>Densidade (%)</th>
                                    <th>Placas afetadas</th>
                                    <th>VD</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {item.defeitos
                                    .slice()
                                    .sort((a, b) => a.tipo - b.tipo)
                                    .map((defeito) => (
                                      <tr key={`${defeito.tipo}-${defeito.severidade}`}>
                                        <td>{defeito.tipo}</td>
                                        <td>{DEFEITO_NOMES[defeito.tipo] ?? `Defeito ${defeito.tipo}`}</td>
                                        <td>{defeito.severidade}</td>
                                        <td>{formatarNumero(defeito.densidade, 2)}</td>
                                        <td>{defeito.placas_afetadas ?? '—'}</td>
                                        <td>{formatarNumero(defeito.vd, 2)}</td>
                                      </tr>
                                    ))}
                                </tbody>
                              </table>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {laudo && (
        <div className="card icp-laudo-card">
          <div className="grid-header">
            <div>
              <h3>Laudo — DNIT 062/2004-PRO</h3>
              <p className="description">
                Seções do item 5.5: juntas/selante, defeitos atípicos, assentamentos,
                buracos e amostras com ICP ≤ 40. Amostras em branco (ICP 100) entram no
                resumo, mas não nas seções de defeitos.
              </p>
            </div>
          </div>

          <div className="icp-laudo-resumo">
            <span>
              <strong>{laudo.total_amostras}</strong> amostras
              {laudo.amostras_em_branco.length > 0
                ? ` · ${laudo.amostras_em_branco.length} em branco`
                : ''}
            </span>
            {laudo.resumo_trecho && (
              <span>
                ICPt {formatarNumero(laudo.resumo_trecho.icp ?? laudo.resumo_trecho.valor, 2)} ·{' '}
                <span className={`icp-conceito-chip ${classeConceito(laudo.resumo_trecho.conceito ?? '')}`}>
                  {laudo.resumo_trecho.conceito ?? '—'}
                </span>
                {laudo.resumo_trecho.N !== undefined ? ` · N ${laudo.resumo_trecho.N}` : ''}
                {laudo.resumo_trecho.n_minimo !== null && laudo.resumo_trecho.n_minimo !== undefined
                  ? ` · n ${laudo.resumo_trecho.n_minimo}`
                  : ''}
              </span>
            )}
            <span className="icp-laudo-criticas">
              ICP ≤ {laudo.limite_icp_critico}: <strong>{laudo.amostras_criticas.length}</strong>
            </span>
          </div>

          <div className="icp-laudo-distribuicao">
            {laudo.distribuicao_conceitos.map((item) => (
              <span key={item.conceito} className={`icp-conceito-chip ${classeConceito(item.conceito)}`}>
                {item.conceito}: {item.quantidade} ({item.percentual.toFixed(0)}%)
              </span>
            ))}
          </div>

          <div className="icp-laudo-filtros">
            <div className="icp-laudo-abas">
              {laudoSecoes.map((secao) => (
                <button
                  key={secao.chave}
                  type="button"
                  className={`btn-sm ${secaoLaudo === secao.chave ? 'ativo' : ''}`}
                  onClick={() => setSecaoLaudo(secao.chave)}
                >
                  {secao.rotulo}
                </button>
              ))}
            </div>
            <label className="icp-laudo-check">
              <input
                type="checkbox"
                checked={apenasCriticos}
                onChange={(e) => setApenasCriticos(e.target.checked)}
              />
              Somente amostras com ICP ≤ {laudo.limite_icp_critico}
            </label>
          </div>

          <div className="table-scroll-container">
            <table className="icp-tabela">
              <thead>
                {secaoLaudo === 'defeitos' && (
                  <tr>
                    <th>Amostra</th><th>KM</th><th>Faixa</th><th>Tipo</th>
                    <th>Defeito</th><th>Sev.</th><th>Dens. (%)</th>
                    <th>Placas</th><th>VD</th>
                  </tr>
                )}
                {secaoLaudo === 'juntas_selante' && (
                  <tr>
                    <th>Amostra</th><th>KM</th><th>Faixa</th><th>Sev.</th>
                    <th>Juntas afetadas</th><th>Dens. (%)</th>
                    <th>Extensão (m)</th><th>VD</th>
                  </tr>
                )}
                {['defeitos_atipicos', 'assentamentos', 'buracos'].includes(secaoLaudo) && (
                  <tr>
                    <th>Amostra</th><th>KM</th><th>Faixa</th><th>Tipo</th>
                    <th>Descrição</th><th>Sev.</th>
                  </tr>
                )}
                {secaoLaudo === 'criticas' && (
                  <tr>
                    <th>Amostra</th><th>KM</th><th>Faixa</th><th>ICP</th><th>Conceito</th>
                  </tr>
                )}
              </thead>
              <tbody>
                {laudoItens.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="icp-detalhe-vazio">
                      Nenhum registro nesta seção.
                    </td>
                  </tr>
                ) : (
                  laudoItens.map((item, indice) => {
                    const critico = item.critico || laudo.amostras_criticas.some((a) => a.amostra === item.amostra)
                    const extra = item as IcpLaudoItem & { icp?: number; conceito?: string | null }
                    return (
                      <tr key={`${item.amostra}-${item.tipo ?? 'x'}-${indice}`} className={critico ? 'icp-linha-critica' : ''}>
                        <td className="icp-amostra">{item.amostra}</td>
                        <td>{formatarNumero(item.km_inicial, 3)}</td>
                        <td>{item.faixa ?? '—'}</td>
                        {secaoLaudo === 'defeitos' && (
                          <>
                            <td>{item.tipo}</td>
                            <td>{item.nome ?? DEFEITO_NOMES[item.tipo ?? -1] ?? '—'}</td>
                            <td>{item.severidade ?? '—'}</td>
                            <td>{formatarNumero(item.densidade, 2)}</td>
                            <td>{item.placas_afetadas ?? '—'}</td>
                            <td>{formatarNumero(item.vd, 2)}</td>
                          </>
                        )}
                        {secaoLaudo === 'juntas_selante' && (
                          <>
                            <td>{item.severidade ?? '—'}</td>
                            <td>{item.juntas_afetadas ?? '—'}</td>
                            <td>{formatarNumero(item.densidade, 2)}</td>
                            <td>{formatarNumero(item.extensao_m, 2)}</td>
                            <td>{formatarNumero(item.vd, 2)}</td>
                          </>
                        )}
                        {['defeitos_atipicos', 'assentamentos', 'buracos'].includes(secaoLaudo) && (
                          <>
                            <td>{item.tipo ?? '—'}</td>
                            <td>{item.nome ?? '—'}</td>
                            <td>{item.severidade ?? '—'}</td>
                          </>
                        )}
                        {secaoLaudo === 'criticas' && (
                          <>
                            <td>{formatarNumero(extra.icp, 2)}</td>
                            <td>
                              <span className={`icp-conceito-chip ${classeConceito(extra.conceito ?? '')}`}>
                                {extra.conceito ?? '—'}
                              </span>
                            </td>
                          </>
                        )}
                      </tr>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {inventario && (
        <div className="icp-inventario-resumo">
          <span>
            <strong>{inventario.placas.length}</strong> placas ·{' '}
            <strong>{inventario.amostras.length}</strong> amostras
            {inventario.trecho ? ` · KM ${formatarNumero(inventario.trecho.km_inicio, 3)} a ${formatarNumero(inventario.trecho.km_fim, 3)}` : ''}
          </span>
          {inventario.descartadas.length > 0 && (
            <span className="icp-aviso">
              {inventario.descartadas.length} placas descartadas na montagem dos blocos.
            </span>
          )}
          {(inventario.blocos_sem_mascara?.length ?? 0) > 0 && (
            <span className="icp-erro">
              {inventario.blocos_sem_mascara?.length} blocos sem máscara (junta/vão
              incoerente):{' '}
              {inventario.blocos_sem_mascara
                ?.slice(0, 6)
                .map((bloco) => `KM ${formatarNumero(bloco.km_inicio, 3)}`)
                .join(', ')}
            </span>
          )}
          {(inventario.avisos?.length ?? 0) > 0 && (
            <span className="icp-aviso">{inventario.avisos?.[0]}</span>
          )}
          {amostrasSemPlacas.length > 0 && (
            <span className="icp-erro">
              {amostrasSemPlacas.length} amostras sem placas: {amostrasSemPlacas.map((a) => a.id).join(', ')}.
            </span>
          )}
          {inventario.placas.length === 0 && (
            <span className="icp-erro">
              Nenhuma placa encontrada. Confira a detecção de juntas e se as faixas da viagem existem.
            </span>
          )}
        </div>
      )}

      {inventario && faixasComPlacas.length > 0 && (
        <div className="card icp-overlay-card">
          <div className="grid-header">
            <div>
              <h3>Blocos do ICP sobre a imagem concatenada</h3>
            </div>
            <div className="km-selector-container">
              <button
                type="button"
                className="btn-sm"
                onClick={() => navegarFaixa(-1)}
                disabled={indiceFaixa <= 0}
                title="Imagem anterior da viagem"
              >
                ◀ Anterior
              </button>
              <label>Visão:</label>
              <select
                value={modoVisao}
                onChange={(e) =>
                  setModoVisao(e.target.value as 'bloco' | 'faixa' | 'inspecao')
                }
                title="Bloco de 20 m, faixa de 5 m ou inspeção de N placas"
              >
                <option value="bloco">Bloco 20 m</option>
                <option value="faixa">Faixa 5 m</option>
                <option value="inspecao">Inspeção (N placas)</option>
              </select>
              {modoVisao === 'inspecao' && (
                <>
                  <label>Placas:</label>
                  <select
                    value={placasPorVez}
                    onChange={(e) => {
                      setPlacasPorVez(Number(e.target.value) || 2)
                      setFaixaSelecionada('')
                    }}
                    title="Quantidade de placas por vez"
                  >
                    {[1, 2, 3, 4, 5, 6, 8, 10].map((n) => (
                      <option key={n} value={n}>{n}</option>
                    ))}
                  </select>
                  <label>Foco:</label>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={opacidadeMascara}
                    onChange={(e) => setOpacidadeMascara(Number(e.target.value))}
                    title="Opacidade da máscara que escurece fora das placas"
                  />
                </>
              )}
              <label>Trecho:</label>
              <select
                value={faixaSelecionada}
                onChange={(e) => {
                  setFaixaSelecionada(e.target.value)
                  setPlacaSelecionada(null)
                  setMarcacaoSelecionada(null)
                }}
              >
                {faixasComPlacas.map((faixa) => (
                  <option key={faixa.arquivo} value={faixa.arquivo}>
                    {faixa.arquivo}{faixa.km_inicio !== null ? ` · KM ${formatarNumero(faixa.km_inicio, 3)}` : ''}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn-sm"
                onClick={() => navegarFaixa(1)}
                disabled={indiceFaixa < 0 || indiceFaixa >= faixasComPlacas.length - 1}
                title="Próxima imagem da viagem"
              >
                Próxima ▶
              </button>
              <button type="button" className="btn-sm" onClick={() => setZoom(100)}>Resetar zoom</button>
              <label>Rótulo:</label>
              <select
                value={novoTipo}
                onChange={(e) => setNovoTipo(e.target.value)}
                title="Tipo do defeito (rótulo ativo para desenhar)"
              >
                {Object.entries(DEFEITO_NOMES).map(([tipo, nome]) => (
                  <option key={tipo} value={tipo}>{tipo} — {nome}</option>
                ))}
              </select>
              {exigeSeveridade && (
                <select
                  value={novaSeveridade}
                  onChange={(e) => setNovaSeveridade(e.target.value)}
                  title="Severidade do rótulo ativo"
                >
                  <option value="A">A</option>
                  <option value="M">M</option>
                  <option value="B">B</option>
                </select>
              )}
              <button
                type="button"
                className={`btn-sm${modoDesenho ? ' is-active' : ''}`}
                onClick={() => setModoDesenho((atual) => !atual)}
                disabled={poligonosPlacas.length === 0}
                title="Atalho: N. Arraste sobre uma placa para criar a caixa com o rótulo ativo"
              >
                {modoDesenho ? 'Desenhando caixa…' : 'Desenhar caixa'}
              </button>
            </div>
          </div>

          <div className="icp-overlay-body">
            <div
              ref={shellRef}
              className="annotation-canvas-shell is-moving"
              onWheel={zoomRoda}
              onScroll={atualizarViewport}
            >
              <div
                className="annotation-stage"
                style={{
                  width: '100%',
                  aspectRatio: imgSize ? `${imgSize.h} / ${imgSize.w}` : undefined,
                  transformOrigin: 'top left',
                  transform: zoom !== 100 ? `scale(${zoom / 100})` : undefined,
                }}
              >
                <canvas ref={canvasRef} />
                <canvas ref={tileCanvasRef} className="annotation-tile-layer" />
                {carregandoImagem && (
                  <div className="annotation-loading" role="status" aria-live="polite">
                    Carregando imagem…
                  </div>
                )}
                <svg
                  ref={svgRef}
                  className="annotation-svg-layer"
                  viewBox={`0 0 ${faixaAtual?.altura_px ?? 5120} 4096`}
                  style={{ cursor: modoDesenho ? 'crosshair' : 'default' }}
                  onPointerDown={aoIniciarDesenho}
                  onPointerMove={aoMoverDesenho}
                  onPointerUp={aoFinalizarDesenho}
                  onPointerCancel={() => setArrasto(null)}
                >
                  {modoVisao === 'inspecao' && (
                    <>
                      <defs>
                        <mask id="icp-foco-placas">
                          <rect
                            x={0}
                            y={0}
                            width={faixaAtual?.altura_px ?? 5120}
                            height={4096}
                            fill="white"
                          />
                          {poligonosPlacas.map(({ placa, pontos }, index) => (
                            <polygon
                              key={`foco-${placa.id}-${index}`}
                              points={pontosSvg(pontos)}
                              fill="black"
                            />
                          ))}
                        </mask>
                      </defs>
                      <rect
                        x={0}
                        y={0}
                        width={faixaAtual?.altura_px ?? 5120}
                        height={4096}
                        fill="#000000"
                        opacity={opacidadeMascara / 100}
                        mask="url(#icp-foco-placas)"
                        pointerEvents="none"
                      />
                    </>
                  )}
                  {deteccoesDaFaixa.map((det, index) => {
                    if (!det.global_box || det.global_box.length < 4) return null
                    const [x1, y1, x2, y2] = det.global_box
                    const rect = paraCanvas(
                      Math.min(x1, x2),
                      Math.min(y1, y2),
                      Math.max(x1, x2),
                      Math.max(y1, y2),
                      faixaAtual?.altura_px ?? 5120,
                    )
                    return (
                      <rect
                        key={`det-${index}`}
                        x={rect.x}
                        y={rect.y}
                        width={rect.width}
                        height={rect.height}
                        fill="none"
                        stroke={corDeteccao(det.classe)}
                        strokeWidth={3}
                        strokeDasharray="14 10"
                        opacity={0.85}
                      />
                    )
                  })}
                  {juntasDoItem.map((junta, index) => {
                    const cor = junta.origem === 'virtual' ? '#F59E0B' : '#22D3EE'
                    return (
                      <g key={`junta-${index}`}>
                        <line
                          x1={junta.xInicio}
                          y1={junta.yInicio}
                          x2={junta.xFim}
                          y2={junta.yFim}
                          stroke={cor}
                          strokeWidth={5}
                          strokeDasharray={junta.origem === 'virtual' ? '20 12' : undefined}
                          opacity={0.9}
                        />
                        <text
                          x={junta.x + 8}
                          y={34}
                          fill={cor}
                          fontSize={30}
                          fontWeight={700}
                          fontFamily="monospace"
                          transform={`rotate(90 ${junta.x + 8} 34)`}
                        >
                          {formatarNumero(junta.km, 3)}
                        </text>
                      </g>
                    )
                  })}
                  {poligonosPlacas.map(({ placa, pontos }) => {
                    const cor = corAmostra(placa.amostra_id)
                    const selecionada = placa.id === placaSelecionada
                    const virtual = placaVirtual(placa)
                    const rotuloX = Math.min(...pontos.map((ponto) => ponto.x)) + 16
                    const rotuloY = Math.min(...pontos.map((ponto) => ponto.y)) + 42
                    return (
                      <g key={placa.id}>
                        <polygon
                          points={pontosSvg(pontos)}
                          fill={selecionada ? `${cor}55` : 'transparent'}
                          stroke={cor}
                          strokeWidth={selecionada ? 7 : 3}
                          strokeDasharray={virtual ? '18 12' : undefined}
                          style={{ cursor: modoDesenho ? 'crosshair' : 'pointer' }}
                          onClick={() => {
                            if (!modoDesenho) abrirPlaca(placa.id)
                          }}
                        >
                          <title>
                            {placa.id} · {formatarNumero(placa.comprimento_m, 2)} m
                            {virtual ? ' · fechado com linha virtual' : ''}
                          </title>
                        </polygon>
                        <text
                          x={rotuloX}
                          y={rotuloY}
                          fill={cor}
                          fontSize={38}
                          fontWeight={800}
                          fontFamily="monospace"
                        >
                          {placa.id}{virtual ? ' ~' : ''}
                        </text>
                      </g>
                    )
                  })}
                  {formasNaImagem.map(({ marcacao, rect, indice }) => {
                    const selecionada = marcacao.id === marcacaoSelecionada
                    const emEdicao =
                      edicaoForma !== null &&
                      edicaoForma.marcacaoId === marcacao.id &&
                      edicaoForma.indice === indice
                    const area = emEdicao && edicaoForma ? edicaoForma.rect : rect
                    const cor = corTipo(marcacao.tipo)
                    const severidade =
                      marcacao.severidade && marcacao.severidade !== 'U'
                        ? `-${marcacao.severidade}`
                        : ''
                    const rotulo = `${marcacao.tipo}${severidade} · ${DEFEITO_NOMES[marcacao.tipo] ?? 'Defeito'}`
                    const fontSize = 44
                    const labelH = 60
                    const labelW = Math.max(160, rotulo.length * 25 + 24)
                    const limiteX = (faixaAtual?.altura_px ?? 5120) - labelW
                    const labelX = Math.min(Math.max(area.x, 0), Math.max(0, limiteX))
                    const acima = area.y - labelH - 4 >= 0
                    const labelY = acima
                      ? area.y - labelH - 4
                      : Math.min(4096 - labelH, area.y + 4)
                    const handleSize = 70
                    return (
                      <g
                        key={`${marcacao.id}-${indice}`}
                        onContextMenu={(event) => aoAbrirMenuClasse(event, marcacao)}
                      >
                        <rect
                          x={area.x}
                          y={area.y}
                          width={area.width}
                          height={area.height}
                          fill={`${cor}${selecionada ? '55' : '26'}`}
                          stroke={cor}
                          strokeWidth={selecionada ? 5 : 2}
                          style={{ cursor: modoDesenho ? 'crosshair' : 'move' }}
                          onPointerDown={
                            modoDesenho
                              ? undefined
                              : (event) =>
                                  aoIniciarEdicao(event, marcacao, indice, 'move')
                          }
                        >
                          <title>
                            {`${rotulo} · clique e arraste para mover; use os cantos para redimensionar`}
                          </title>
                        </rect>
                        <g
                          className="annotation-label"
                          pointerEvents="none"
                          transform={`translate(${labelX}, ${labelY})`}
                        >
                          <rect width={labelW} height={labelH} rx={8} fill={cor} />
                          <text
                            x={10}
                            y={fontSize + 4}
                            fill="#06121f"
                            fontSize={fontSize}
                            fontWeight={800}
                            fontFamily="monospace"
                          >
                            {rotulo}
                          </text>
                        </g>
                        {selecionada &&
                          !modoDesenho &&
                          (['nw', 'ne', 'sw', 'se'] as const).map((handle) => {
                            const hx = handle.endsWith('w')
                              ? area.x
                              : area.x + area.width
                            const hy = handle.startsWith('n')
                              ? area.y
                              : area.y + area.height
                            return (
                              <rect
                                key={handle}
                                className={`annotation-handle annotation-handle-${handle}`}
                                x={hx - handleSize / 2}
                                y={hy - handleSize / 2}
                                width={handleSize}
                                height={handleSize}
                                fill="#fff"
                                stroke={cor}
                                strokeWidth={3}
                                onPointerDown={(event) => {
                                  event.stopPropagation()
                                  aoIniciarEdicao(event, marcacao, indice, 'resize', handle)
                                }}
                              />
                            )
                          })}
                      </g>
                    )
                  })}
                  {arrasto && (
                    <rect
                      x={Math.min(arrasto.x0, arrasto.x1)}
                      y={Math.min(arrasto.y0, arrasto.y1)}
                      width={Math.abs(arrasto.x1 - arrasto.x0)}
                      height={Math.abs(arrasto.y1 - arrasto.y0)}
                      fill="rgba(99, 102, 241, 0.15)"
                      stroke="#6366f1"
                      strokeWidth={3}
                      strokeDasharray="18 12"
                      pointerEvents="none"
                    />
                  )}
                </svg>
              </div>
            </div>

            <aside className="icp-overlay-lista">
              <div className="icp-objetos-header">
                <h4>Objetos</h4>
                <button
                  type="button"
                  className="btn-sm"
                  onClick={deselecionar}
                  disabled={!marcacaoSelecionada}
                >
                  Desmarcar
                </button>
              </div>
              {marcacoesNaImagem.length === 0 && (
                <p className="icp-detalhe-vazio">Nenhuma anotação nesta imagem.</p>
              )}
              <ul>
                {marcacoesNaImagem.map((marcacao) => (
                  <li
                    key={marcacao.id}
                    className={marcacao.id === marcacaoSelecionada ? 'ativa' : ''}
                    onClick={() => selecionarMarcacao(marcacao)}
                  >
                    <span
                      className="icp-placa-cor"
                      style={{ background: corTipo(marcacao.tipo) }}
                    />
                    <span className="icp-placa-id">
                      {marcacao.tipo} — {DEFEITO_NOMES[marcacao.tipo] ?? 'Defeito'}
                    </span>
                    <span className="icp-placa-meta">
                      {marcacao.placa_id} · {marcacao.severidade} ·{' '}
                      {marcacao.formas?.length ?? 0} caixa(s)
                    </span>
                  </li>
                ))}
              </ul>

              <div className="icp-placa-detalhe">
                <h4>{marcacaoAtual ? 'Propriedades' : 'Como rotular'}</h4>
                {marcacaoAtual ? (
                  <>
                    <p className="icp-placa-faixa">
                      Placa {marcacaoAtual.placa_id} · {marcacaoAtual.severidade}
                    </p>
                    <div className="icp-classe-campos">
                      <label>
                        <span>Classe</span>
                        <select
                          value={String(marcacaoAtual.tipo)}
                          disabled={salvandoMarcacao}
                          onChange={(e) => {
                            const tipo = Number(e.target.value)
                            const severidade = severidadeParaTipo(
                              tipo,
                              marcacaoAtual.severidade,
                            )
                            setNovoTipo(String(tipo))
                            setNovaSeveridade(severidade)
                            void persistirClasse(marcacaoAtual, tipo, severidade)
                          }}
                        >
                          {Object.entries(DEFEITO_NOMES).map(([tipo, nome]) => (
                            <option key={tipo} value={tipo}>
                              {tipo} — {nome}
                            </option>
                          ))}
                        </select>
                      </label>
                      {TIPOS_CLASSE.has(marcacaoAtual.tipo) && (
                        <label>
                          <span>Severidade</span>
                          <select
                            value={marcacaoAtual.severidade}
                            disabled={salvandoMarcacao}
                            onChange={(e) => {
                              const severidade = e.target.value
                              setNovaSeveridade(severidade)
                              void persistirClasse(
                                marcacaoAtual,
                                marcacaoAtual.tipo,
                                severidade,
                              )
                            }}
                          >
                            <option value="A">A</option>
                            <option value="M">M</option>
                            <option value="B">B</option>
                          </select>
                        </label>
                      )}
                    </div>
                    {tipoAuto && (
                      <p className="icp-recorte-dica">
                        Severidade calculada pela geometria. Preencha os atributos e
                        clique em "Atualizar objeto".
                      </p>
                    )}
                    <div className="icp-marcacao-form">
                      {tipoAuto && tipoSelecionado === 2 && (
                        <input
                          type="number"
                          min="0"
                          placeholder="Nº fissuras na área"
                          value={geoFissuras}
                          onChange={(e) => setGeoFissuras(e.target.value)}
                        />
                      )}
                      {tipoAuto && tipoSelecionado === 7 && (
                        <>
                          <input
                            type="number"
                            min="0"
                            step="0.1"
                            placeholder="Abertura (mm)"
                            value={geoAbertura}
                            onChange={(e) => setGeoAbertura(e.target.value)}
                          />
                          <input
                            type="number"
                            min="0"
                            step="0.1"
                            placeholder="Degrau (mm)"
                            value={geoDegrau}
                            onChange={(e) => setGeoDegrau(e.target.value)}
                          />
                          <label className="icp-geo-tratada">
                            <input
                              type="checkbox"
                              checked={geoTratada}
                              onChange={(e) => setGeoTratada(e.target.checked)}
                            />
                            Tratada
                          </label>
                        </>
                      )}
                      {tipoAuto && tipoSelecionado === 14 && (
                        <input
                          type="number"
                          min="0"
                          max="100"
                          step="0.1"
                          placeholder="Escamação (%)"
                          value={geoEscamacao}
                          onChange={(e) => setGeoEscamacao(e.target.value)}
                        />
                      )}
                      {tipoAuto && (tipoSelecionado === 3 || tipoSelecionado === 12) && (
                        <>
                          <input
                            type="number"
                            min="2"
                            placeholder="Nº pedaços"
                            value={geoPedacos}
                            onChange={(e) => setGeoPedacos(e.target.value)}
                          />
                          <select
                            value={geoSevMaioria}
                            onChange={(e) => setGeoSevMaioria(e.target.value)}
                          >
                            <option value="B">Maioria B</option>
                            <option value="M">Maioria M</option>
                            <option value="A">Maioria A</option>
                          </select>
                        </>
                      )}
                      {!tipoAuto && (
                        <span className="icp-detalhe-vazio">
                          Sem atributos de geometria para este tipo.
                        </span>
                      )}
                    </div>
                    {(marcacaoAtual.formas?.length ?? 0) > 0 && (
                      <div className="icp-formas-chips">
                        {(marcacaoAtual.formas ?? []).map((_, indice) => (
                          <button
                            type="button"
                            key={`salva-${indice}`}
                            className="icp-forma-chip"
                            title="Remover esta caixa"
                            onClick={() => aoRemoverForma(marcacaoAtual, indice)}
                          >
                            caixa {indice + 1} ×
                          </button>
                        ))}
                      </div>
                    )}
                    <div className="icp-marcacao-acoes">
                      <button
                        type="button"
                        className="btn-sm btn-primary"
                        onClick={atualizarObjeto}
                        disabled={salvandoMarcacao}
                      >
                        {salvandoMarcacao ? 'Salvando...' : 'Atualizar objeto'}
                      </button>
                      <button
                        type="button"
                        className="btn-sm"
                        onClick={() => aoRemoverMarcacao(marcacaoAtual.id)}
                      >
                        Remover objeto
                      </button>
                    </div>
                  </>
                ) : (
                  <p className="icp-recorte-dica">
                    Escolha o rótulo na barra e clique em "Desenhar caixa" (atalho N);
                    arraste sobre a placa — o objeto é criado na hora. Clique num objeto
                    para selecioná-lo: arraste a caixa para mover, use os cantos brancos
                    para redimensionar e clique com o botão direito para trocar a classe.
                  </p>
                )}
                {erroMarcacao && <p className="icp-erro">{erroMarcacao}</p>}
                {resultadoAmostra && (
                  <p className="icp-composicao">
                    Amostra {resultadoAmostra.amostra}: ICP{' '}
                    {formatarNumero(resultadoAmostra.icp, 2)} ·{' '}
                    {resultadoAmostra.composicao
                      ? `${resultadoAmostra.composicao.defeitos_ficha} da ficha + ${resultadoAmostra.composicao.marcacoes_manuais} manual(is)`
                      : `${resultadoAmostra.defeitos.length} defeito(s)`}
                  </p>
                )}
              </div>

              <h4>Placas nesta imagem</h4>
              {placasDaFaixa.length === 0 && (
                <p className="icp-detalhe-vazio">Nenhuma placa nesta imagem.</p>
              )}
              <ul>
                {placasDaFaixa.map((placa) => (
                  <li
                    key={placa.id}
                    className={placa.id === placaSelecionada ? 'ativa' : ''}
                    onClick={() => abrirPlaca(placa.id)}
                  >
                    <span className="icp-placa-cor" style={{ background: corAmostra(placa.amostra_id) }} />
                    <span className="icp-placa-id">{placa.id}</span>
                    <span className="icp-placa-meta">
                      {placa.amostra_id} · {formatarNumero(placa.comprimento_m, 2)} m
                    </span>
                  </li>
                ))}
              </ul>
            </aside>
          </div>
          {menuClasse && (
            <div
              className="annotation-class-menu"
              style={{ left: menuClasse.x, top: menuClasse.y }}
              onMouseLeave={() => setMenuClasse(null)}
            >
              <div className="annotation-class-menu-title">Trocar classe</div>
              {Object.entries(DEFEITO_NOMES).map(([tipo, nome]) => (
                <button
                  key={tipo}
                  type="button"
                  className="annotation-class-menu-item"
                  onClick={() => aoEscolherClasse(Number(tipo))}
                >
                  <span
                    className="annotation-class-dot"
                    style={{ backgroundColor: corTipo(Number(tipo)) }}
                  />
                  <span>{tipo}</span>
                  <small>{nome}</small>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
