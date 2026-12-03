import axios from 'axios'
import type {
  IGGResult,
  ModeloInfo,
  AnaliseResponse,
  Deteccao,
  IcpImportResponse,
  IcpResultado,
  IcpInventario,
  IcpPlaca,
  IcpAmostra,
  IcpForma,
  IcpMarcacao,
  IcpMarcacoesResponse,
  IcpMarcacaoMutacaoResponse,
  IcpPremarcacao,
  IcpPremarcacoesResponse,
  IcpLaudo,
} from '../types'

const api = axios.create({
  baseURL: '/api',
})

export async function fetchModelos(): Promise<ModeloInfo[]> {
  const { data } = await api.get('/modelos')
  return data
}

export async function fetchModeloConfig(id: string) {
  const { data } = await api.get(`/modelos/${id}/config`)
  return data
}

export async function calcularIGG(payload: unknown): Promise<IGGResult> {
  const { data } = await api.post('/relatorios/igg', payload)
  return data
}

export async function gerarRetigrafico(payload: unknown) {
  const { data } = await api.post('/relatorios/retigrafico', payload)
  return data
}

export async function exportarANTT(payload: unknown) {
  const { data } = await api.post('/relatorios/antt', payload)
  return data
}

export async function listarPasta(caminho: string) {
  const { data } = await api.get('/pastas/listar', { params: { caminho } })
  return data as {
    atual: string
    pai: string | null
    pastas: { nome: string; caminho: string; tipo: string }[]
    arquivos: { nome: string; caminho: string; tipo: string; tamanho: number }[]
  }
}

export interface FaixaInfo {
  arquivo: string
  faixa_index: number
  km_inicio: number | null
  km_fim: number | null
  altura_px: number
  bloco_indice?: number
}

export interface LoteInfo {
  indice: number
  lado: string
  total_faixas: number
  faixas: FaixaInfo[]
  imagens_no_lote: number
}

export interface JobEnqueueResponse {
  status: string
  job_id: string
}

export interface JobStatusResponse {
  status: string
  resultado?: {
    total_lotes: number
    lotes: LoteInfo[]
    destino: string
  }
  total_lotes?: number
  error?: string
}

export async function processarPasta(
  pastaOrigem: string,
  viagemNome: string,
  kmInicial?: number,
  kmFinal?: number | null,
  tipoPista?: string,
  sentido?: string,
  faixa?: number | null,
  tipoAnalise: 'igg' | 'icp' = 'igg',
  juntas?: Record<string, unknown>,
  tamanhoAmostra?: number,
): Promise<JobEnqueueResponse> {
  const { data } = await api.post('/pastas/processar', {
    pasta_origem: pastaOrigem,
    viagem_nome: viagemNome,
    km_inicial: kmInicial,
    km_final: kmFinal,
    tipo_pista: tipoPista,
    sentido: sentido,
    faixa: faixa,
    tipo_analise: tipoAnalise,
    juntas,
    tamanho_amostra: tamanhoAmostra,
  })
  return data
}

export async function getJobStatus(jobId: string): Promise<JobStatusResponse> {
  const { data } = await api.get(`/pastas/status/${jobId}`)
  return data
}

export interface JobInfo {
  job_id: string
  status: string
  meta?: {
    viagem: string
    pasta: string
    km_inicial: number
    km_final: number
    tipo_pista?: string
    sentido?: string
    faixa?: number | null
    tipo_modelo?: string
    tipo?: string
    tipo_analise?: string
  }
  progress?: {
    current_lote: number
    total_lotes: number
    progress_msg: string
  } | null
  resultado?: {
    total_lotes: number
    lotes: LoteInfo[]
    destino: string
    tipo_analise?: string
    total_faixas?: number
    total_placas?: number
    total_amostras?: number
    total_rois?: number
    placas_geradas?: boolean
    avisos?: string[]
  }
  error?: string
  criado_em?: string
}

export async function listarJobs(): Promise<JobInfo[]> {
  const { data } = await api.get('/pastas/jobs')
  return data
}

export async function deletarJob(jobId: string): Promise<void> {
  await api.delete(`/pastas/jobs/${jobId}`)
}

export function getConcatenadaUrl(viagemNome: string, arquivo: string): string {
  return `/api/pastas/faixa/${encodeURIComponent(viagemNome)}/${encodeURIComponent(arquivo)}`
}

export function getPreviewUrl(viagemNome: string, arquivo: string): string {
  return `/api/pastas/faixa/${encodeURIComponent(viagemNome)}/${encodeURIComponent(arquivo)}/preview`
}

export function getIntervaloUrl(
  viagemNome: string,
  kmInicio: number,
  kmFim: number,
): string {
  const params = new URLSearchParams({
    km_inicio: String(kmInicio),
    km_fim: String(kmFim),
  })
  return `/api/pastas/intervalo/${encodeURIComponent(viagemNome)}?${params.toString()}`
}

export interface ImagemItem {
  arquivo?: string
  kmInicio?: number
  kmFim?: number
}

function paramsItemImagem(item: ImagemItem): URLSearchParams {
  const params = new URLSearchParams()
  if (item.arquivo) {
    params.set('arquivo', item.arquivo)
  } else {
    if (item.kmInicio !== undefined) params.set('km_inicio', String(item.kmInicio))
    if (item.kmFim !== undefined) params.set('km_fim', String(item.kmFim))
  }
  return params
}

export function getImagemUrl(
  viagemNome: string,
  item: ImagemItem,
  larguraMax = 1024,
  qualidade = 60,
): string {
  const params = paramsItemImagem(item)
  params.set('largura_max', String(larguraMax))
  params.set('qualidade', String(qualidade))
  return `/api/pastas/imagem/${encodeURIComponent(viagemNome)}?${params.toString()}`
}

export function getTileUrl(
  viagemNome: string,
  item: ImagemItem,
  x: number,
  y: number,
  tamanho = 256,
  qualidade = 85,
): string {
  const params = paramsItemImagem(item)
  params.set('x', String(x))
  params.set('y', String(y))
  params.set('tamanho', String(tamanho))
  params.set('qualidade', String(qualidade))
  return `/api/pastas/tile/${encodeURIComponent(viagemNome)}?${params.toString()}`
}

export async function executarInferencia(
  viagemNome: string,
  tipoModelo = 'igg',
  tipoPista = 'simples',
  sentido = 'crescente',
  faixa: number | null = null,
): Promise<JobEnqueueResponse> {
  const { data } = await api.post(`/pastas/analisar/${encodeURIComponent(viagemNome)}`, {
    tipo_modelo: tipoModelo,
    tipo_pista: tipoPista,
    sentido: sentido,
    faixa: faixa,
  })
  return data
}

export function getAnaliseUrl(viagemNome: string): string {
  return `/api/pastas/analise/${encodeURIComponent(viagemNome)}`
}

export async function carregarAnalise(viagemNome: string): Promise<AnaliseResponse> {
  const { data } = await api.get(`/pastas/analise/${encodeURIComponent(viagemNome)}`)
  return data
}

export interface FonteResponse {
  id: string
  nome: string
  origem: string
  destino: string
}

export async function fetchFontes(): Promise<FonteResponse[]> {
  const { data } = await api.get('/pastas/config/fontes')
  return data.fontes ?? []
}

export async function salvarAnaliseEditada(
  viagemNome: string,
  deteccoesPorImagem: Record<string, Deteccao[]>,
  parametrosPorKm?: Record<string, Record<string, string[]>>,
): Promise<{ status: string; imagens_atualizadas: number; parametros_atualizados: number }> {
  const { data } = await api.post(`/pastas/analise/${encodeURIComponent(viagemNome)}/salvar`, {
    deteccoes_por_imagem: deteccoesPorImagem,
    parametros_por_km: parametrosPorKm,
  })
  return data
}

export interface UploadSessaoResponse {
  upload_id: string
  chunk_size: number
}

export interface UploadFinalizadoResponse {
  status: string
  viagem: string
  pasta: string
  total_imagens: number
  jobs?: { arquivo: string; job_id: string }[]
  erros?: string[]
}

export interface UploadItem {
  viagem: string
  pasta: string
  total_imagens: number
  tamanho_bytes: number
}

export async function criarSessaoUpload(viagem: string): Promise<UploadSessaoResponse> {
  const { data } = await api.post('/uploads/sessao', { viagem })
  return data
}

export async function enviarChunk(
  uploadId: string,
  nome: string,
  indice: number,
  parte: Blob,
): Promise<void> {
  const form = new FormData()
  form.append('nome', nome)
  form.append('indice', String(indice))
  form.append('parte', parte)
  await api.post(`/uploads/sessao/${uploadId}/chunk`, form)
}

export async function finalizarUpload(
  uploadId: string,
  arquivos: { nome: string; tamanho: number }[],
): Promise<UploadFinalizadoResponse> {
  const { data } = await api.post(`/uploads/sessao/${uploadId}/finalizar`, { arquivos })
  return data
}

export async function cancelarUpload(uploadId: string): Promise<void> {
  await api.delete(`/uploads/sessao/${uploadId}`)
}

export async function listarUploads(): Promise<UploadItem[]> {
  const { data } = await api.get('/uploads/listar')
  return data.uploads ?? []
}

// ── ICP (pavimento rígido) ───────────────────────────────────────────────────

export async function importarFichaIcp(
  viagemNome: string,
  arquivo: File,
): Promise<IcpImportResponse> {
  const form = new FormData()
  form.append('file', arquivo)
  const { data } = await api.post(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}`,
    form,
  )
  return data
}

export async function listarIcp(viagemNome: string): Promise<IcpResultado[]> {
  const { data } = await api.get(`/relatorios/icp/${encodeURIComponent(viagemNome)}`)
  return data
}

export async function obterPlacasIcp(
  viagemNome: string,
): Promise<IcpInventario> {
  const { data } = await api.get(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/placas`,
  )
  return data
}

export interface IcpPlacaDetalhe {
  viagem: string
  placa: IcpPlaca
  amostra: IcpAmostra | null
  anterior: string | null
  proxima: string | null
  recorte_disponivel: boolean
  recorte_url: string | null
}

export async function obterPlacaIcp(
  viagemNome: string,
  placaId: string,
): Promise<IcpPlacaDetalhe> {
  const { data } = await api.get(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/placas/${encodeURIComponent(placaId)}`,
  )
  return data
}

export function getIcpRecorteUrl(viagemNome: string, placaId: string): string {
  return `/api/relatorios/icp/${encodeURIComponent(viagemNome)}/placas/${encodeURIComponent(placaId)}/recorte`
}

export interface CriarMarcacaoIcpPayload {
  placa_id: string
  classe?: string
  tipo: number
  severidade: string
  geometria?: Record<string, unknown>
  formas?: IcpForma[]
  autor?: string
}

export interface AtualizarMarcacaoIcpPayload {
  tipo?: number
  severidade?: string
  classe?: string
  geometria?: Record<string, unknown>
  formas?: IcpForma[]
  autor?: string
}

export async function listarMarcacoesIcp(
  viagemNome: string,
  amostra?: string,
): Promise<IcpMarcacao[]> {
  const { data } = await api.get<IcpMarcacoesResponse>(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/marcacoes`,
    { params: amostra ? { amostra } : undefined },
  )
  return data.marcacoes ?? []
}

export async function criarMarcacaoIcp(
  viagemNome: string,
  payload: CriarMarcacaoIcpPayload,
): Promise<IcpMarcacaoMutacaoResponse> {
  const { data } = await api.post(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/marcacoes`,
    payload,
  )
  return data
}

export async function atualizarMarcacaoIcp(
  viagemNome: string,
  marcacaoId: string,
  payload: AtualizarMarcacaoIcpPayload,
): Promise<IcpMarcacaoMutacaoResponse> {
  const { data } = await api.patch(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/marcacoes/${encodeURIComponent(marcacaoId)}`,
    payload,
  )
  return data
}

export async function removerMarcacaoIcp(
  viagemNome: string,
  marcacaoId: string,
): Promise<IcpMarcacaoMutacaoResponse> {
  const { data } = await api.delete(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/marcacoes/${encodeURIComponent(marcacaoId)}`,
  )
  return data
}

export async function listarPremarcacoesIcp(
  viagemNome: string,
): Promise<IcpPremarcacoesResponse> {
  const { data } = await api.get<IcpPremarcacoesResponse>(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/premarcacoes`,
  )
  return data
}

export async function atualizarPremarcacaoIcp(
  viagemNome: string,
  premarcacaoId: string,
  payload: { tipo?: number; severidade?: string },
): Promise<{ status: string; premarcacao: IcpPremarcacao }> {
  const { data } = await api.patch(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/premarcacoes/${encodeURIComponent(premarcacaoId)}`,
    payload,
  )
  return data
}

export async function confirmarPremarcacaoIcp(
  viagemNome: string,
  premarcacaoId: string,
  autor?: string,
): Promise<{ status: string; premarcacao: IcpPremarcacao; resultado: IcpResultado | null }> {
  const { data } = await api.post(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/premarcacoes/${encodeURIComponent(premarcacaoId)}/confirmar`,
    { autor },
  )
  return data
}

export async function descartarPremarcacaoIcp(
  viagemNome: string,
  premarcacaoId: string,
): Promise<{ status: string; premarcacao: IcpPremarcacao }> {
  const { data } = await api.post(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/premarcacoes/${encodeURIComponent(premarcacaoId)}/descartar`,
  )
  return data
}

export async function obterLaudoIcp(viagemNome: string): Promise<IcpLaudo> {
  const { data } = await api.get<IcpLaudo>(
    `/relatorios/icp/${encodeURIComponent(viagemNome)}/laudo`,
  )
  return data
}

export function getIcpExportUrl(viagemNome: string): string {
  return `/api/relatorios/icp/${encodeURIComponent(viagemNome)}/exportar.xlsx`
}

export function getIcpLaudoCsvUrl(viagemNome: string): string {
  return `/api/relatorios/icp/${encodeURIComponent(viagemNome)}/laudo.csv`
}

export function getIcpLaudoPdfUrl(viagemNome: string): string {
  return `/api/relatorios/icp/${encodeURIComponent(viagemNome)}/laudo.pdf`
}

export async function listarFaixas(viagemNome: string): Promise<FaixaInfo[]> {
  const { data } = await api.get(`/pastas/faixas/${encodeURIComponent(viagemNome)}`)
  return data.faixas ?? []
}
