import { Effect } from 'effect'
import type { paths } from './schema'

const API_BASE = ''

export type HealthResponse =
  paths['/api/health']['get']['responses']['200']['content']['application/json']

export class ApiError {
  readonly _tag = 'ApiError'
  constructor(readonly message: string) {}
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

export const fetchHealth = (): Promise<HealthResponse> =>
  Effect.runPromise(getJson<HealthResponse>('/api/health'))
