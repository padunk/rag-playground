import { Effect, Option, Schema, Stream } from 'effect'
import type { paths } from './schema'
import { ApiError } from './client'

export type AskParams =
  paths['/api/ask']['post']['requestBody']['content']['application/json']

const Hit = Schema.Struct({
  chunk_id: Schema.String,
  file_id: Schema.String,
  file_name: Schema.String,
  chunk_index: Schema.Number,
  start: Schema.Number,
  end: Schema.Number,
  text: Schema.String,
  score: Schema.Number,
  matched_queries: Schema.Array(Schema.Number),
})

const Trace = Schema.Struct({
  queries: Schema.Array(Schema.String),
  k: Schema.Number,
  multi_query: Schema.Boolean,
  translator: Schema.String,
  hits: Schema.Array(Hit),
})

// Wire format is `event: <name>\ndata: <json>`; we fold the name into the payload as `event`.
export const AskEvent = Schema.Union(
  Schema.Struct({ event: Schema.Literal('trace'), data: Trace }),
  Schema.Struct({ event: Schema.Literal('token'), data: Schema.Struct({ text: Schema.String }) }),
  Schema.Struct({ event: Schema.Literal('done'), data: Schema.Struct({}) }),
  Schema.Struct({ event: Schema.Literal('run'), data: Schema.Struct({ run_id: Schema.String }) }),
  Schema.Struct({
    event: Schema.Literal('error'),
    data: Schema.Struct({ code: Schema.String, message: Schema.String }),
  }),
)
export type AskEvent = typeof AskEvent.Type
export type AskTrace = typeof Trace.Type

interface Frame {
  event: string
  data: string
}

/** Fold SSE lines into complete (event, data) frames. */
export const sseFrames = <E>(lines: Stream.Stream<string, E>): Stream.Stream<Frame, E> =>
  lines.pipe(
    Stream.mapAccum({ event: 'message', data: '' } as Frame, (st, line) => {
      if (line === '') {
        const out = st.data ? Option.some(st) : Option.none<Frame>()
        return [{ event: 'message', data: '' }, out] as const
      }
      if (line.startsWith('event:')) return [{ ...st, event: line.slice(6).trim() }, Option.none<Frame>()] as const
      if (line.startsWith('data:')) {
        const piece = line.slice(5).replace(/^ /, '')
        return [{ ...st, data: st.data ? `${st.data}\n${piece}` : piece }, Option.none<Frame>()] as const
      }
      return [st, Option.none<Frame>()] as const
    }),
    Stream.filterMap((o) => o),
  )

const decodeFrame = (f: Frame): Effect.Effect<AskEvent, ApiError> =>
  Effect.try({
    try: () => JSON.parse(f.data) as unknown,
    catch: () => new ApiError('Malformed event from server.'),
  }).pipe(
    Effect.flatMap((data) =>
      Schema.decodeUnknown(AskEvent)({ event: f.event, data }).pipe(
        Effect.mapError(() => new ApiError(`Unexpected "${f.event}" event from server.`)),
      ),
    ),
  )

const openStream = (params: AskParams): Effect.Effect<ReadableStream<Uint8Array>, ApiError> =>
  Effect.tryPromise({
    try: async (signal) => {
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify(params),
        signal,
      })
      if (!res.ok || !res.body) {
        const err = (await res.json().catch(() => null)) as {
          message?: string
          detail?: { msg?: string; loc?: (string | number)[] }[]
        } | null
        const first = err?.detail?.[0]
        const detail = first ? `${first.loc?.at(-1) ?? 'request'}: ${first.msg}` : undefined
        throw new Error(err?.message ?? detail ?? `Request failed (HTTP ${res.status})`)
      }
      return res.body
    },
    catch: (e) => new ApiError(e instanceof Error ? e.message : String(e)),
  })

/** Two-phase response: a `trace` event first, then `token`s, then `done` (or `error`). */
export const askEvents = (params: AskParams): Stream.Stream<AskEvent, ApiError> =>
  Stream.unwrap(
    openStream(params).pipe(
      Effect.map((body) =>
        Stream.fromReadableStream(
          () => body,
          (e) => new ApiError(e instanceof Error ? e.message : String(e)),
        ).pipe(
          Stream.decodeText(),
          Stream.splitLines,
          sseFrames,
          Stream.mapEffect(decodeFrame),
        ),
      ),
    ),
  )
