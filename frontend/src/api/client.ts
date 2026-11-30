import { Effect, Either } from 'effect'
import type { paths } from './schema'

const API_BASE = ''

export type HealthResponse =
  paths['/api/health']['get']['responses']['200']['content']['application/json']

export type FileRecord =
  paths['/api/files']['get']['responses']['200']['content']['application/json'][number]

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
