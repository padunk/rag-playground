import { Effect, Either } from 'effect'
import type { paths } from './schema'

const API_BASE = ''

export type HealthResponse =
  paths['/api/health']['get']['responses']['200']['content']['application/json']

export type FileRecord =
  paths['/api/files']['get']['responses']['200']['content']['application/json'][number]

export type ChunkParams =
  paths['/api/files/{file_id}/chunks/preview']['post']['requestBody']['content']['application/json']

export type ChunkPreview =
  paths['/api/files/{file_id}/chunks/preview']['post']['responses']['200']['content']['application/json']

export type IndexResult = paths['/api/index']['get']['responses']['200']['content']['application/json']

export type RetrieveParams =
  paths['/api/retrieve']['post']['requestBody']['content']['application/json']

export type RetrievalTrace =
  paths['/api/retrieve']['post']['responses']['200']['content']['application/json']

export type RunSummary = paths['/api/runs']['get']['responses']['200']['content']['application/json'][number]

export type Run =
  paths['/api/runs/{run_id}']['get']['responses']['200']['content']['application/json']

export class ApiError extends Error {
  readonly _tag = 'ApiError'
}

export class UploadRejected extends Error {
  readonly _tag = 'UploadRejected'
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message)
  }
}

const getJson = <T>(path: string): Effect.Effect<T, ApiError> =>
  Effect.tryPromise({
    try: async () => {
      const res = await fetch(`${API_BASE}${path}`)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      return (await res.json()) as T
    },
    catch: (e) => new ApiError(e instanceof Error ? e.message : String(e)),
  })

const sendFile = (file: File): Effect.Effect<FileRecord, UploadRejected | ApiError> =>
  Effect.tryPromise({
    try: async () => {
      const body = new FormData()
      body.append('file', file)
      const res = await fetch(`${API_BASE}/api/files`, { method: 'POST', body })
      if (!res.ok) {
        const err = (await res.json().catch(() => null)) as {
          code?: string
          message?: string
        } | null
        throw new UploadRejected(
          err?.code ?? `http_${res.status}`,
          err?.message ?? `Upload failed (HTTP ${res.status})`,
        )
      }
      return (await res.json()) as FileRecord
    },
    catch: (e) =>
      e instanceof UploadRejected
        ? e
        : new ApiError(e instanceof Error ? e.message : String(e)),
  })

const postChunkPreview = (
  fileId: string,
  params: ChunkParams,
): Effect.Effect<ChunkPreview, ApiError> =>
  Effect.tryPromise({
    try: async () => {
      const res = await fetch(`${API_BASE}/api/files/${encodeURIComponent(fileId)}/chunks/preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      })
      if (!res.ok) {
        const err = (await res.json().catch(() => null)) as {
          message?: string
          detail?: { msg?: string }[] | string
        } | null
        const detail = Array.isArray(err?.detail) ? err.detail[0]?.msg : err?.detail
        throw new Error(err?.message ?? detail ?? `HTTP ${res.status}`)
      }
      return (await res.json()) as ChunkPreview
    },
    catch: (e) => new ApiError(e instanceof Error ? e.message : String(e)),
  })

const postIndex = (params: ChunkParams): Effect.Effect<IndexResult, ApiError> =>
  Effect.tryPromise({
    try: async () => {
      const res = await fetch(`${API_BASE}/api/index`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      })
      if (!res.ok) {
        const err = (await res.json().catch(() => null)) as { message?: string } | null
        throw new Error(err?.message ?? `Indexing failed (HTTP ${res.status})`)
      }
      return (await res.json()) as IndexResult
    },
    catch: (e) => new ApiError(e instanceof Error ? e.message : String(e)),
  })

const runOrThrow = <A, E>(effect: Effect.Effect<A, E>): Promise<A> =>
  Effect.runPromise(Effect.either(effect)).then((result) => {
    if (Either.isLeft(result)) throw result.left
    return result.right
  })

export const fetchHealth = (): Promise<HealthResponse> =>
  runOrThrow(getJson<HealthResponse>('/api/health'))

export const listFiles = (): Promise<FileRecord[]> =>
  runOrThrow(getJson<FileRecord[]>('/api/files'))

export const uploadFile = (file: File): Promise<FileRecord> =>
  runOrThrow(sendFile(file))

export const previewChunks = (fileId: string, params: ChunkParams): Promise<ChunkPreview> =>
  runOrThrow(postChunkPreview(fileId, params))

export const getIndex = (): Promise<IndexResult> => runOrThrow(getJson<IndexResult>('/api/index'))

export const buildIndex = (params: ChunkParams): Promise<IndexResult> =>
  runOrThrow(postIndex(params))

export const retrieveChunks = async (params: RetrieveParams): Promise<RetrievalTrace> => {
  const res = await fetch(`${API_BASE}/api/retrieve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  })
  if (!res.ok) {
    const err = (await res.json().catch(() => null)) as {
      message?: string
      detail?: { msg?: string }[] | string
    } | null
    const detail = Array.isArray(err?.detail) ? err.detail[0]?.msg : err?.detail
    throw new ApiError(err?.message ?? detail ?? `Retrieval failed (HTTP ${res.status})`)
  }
  return (await res.json()) as RetrievalTrace
}

export const listRuns = (): Promise<RunSummary[]> => runOrThrow(getJson<RunSummary[]>('/api/runs'))

export const getRun = (id: string): Promise<Run> =>
  runOrThrow(getJson<Run>(`/api/runs/${encodeURIComponent(id)}`))

export interface ScoreParams {
  provider: 'openai_compatible' | 'anthropic'
  model: string
  api_key: string
  base_url: string | null
}

/** Explicit, opt-in: costs several LLM calls on the user's key. */
export const scoreRun = async (id: string, params: ScoreParams): Promise<Run> => {
  const res = await fetch(`${API_BASE}/api/runs/${encodeURIComponent(id)}/score`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  })
  if (!res.ok) {
    const err = (await res.json().catch(() => null)) as {
      message?: string
      detail?: { msg?: string }[] | string
    } | null
    const detail = Array.isArray(err?.detail) ? err.detail[0]?.msg : err?.detail
    throw new ApiError(err?.message ?? detail ?? `Scoring failed (HTTP ${res.status})`)
  }
  return (await res.json()) as Run
}
