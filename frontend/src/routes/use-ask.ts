import { useCallback, useEffect, useRef, useState } from 'react'
import { Effect, Fiber, Stream } from 'effect'
import { askEvents, type AskParams } from '../api/ask'
import { idleAsk, reduceAsk, startedAsk, type AskState } from './ask-state'

export function useAsk() {
  const [state, setState] = useState<AskState>(idleAsk)
  const fiber = useRef<Fiber.RuntimeFiber<void> | null>(null)

  const cancel = useCallback(() => {
    if (fiber.current) {
      void Effect.runFork(Fiber.interrupt(fiber.current))
      fiber.current = null
    }
  }, [])

  const reset = useCallback(() => {
    cancel()
    setState(idleAsk)
  }, [cancel])

  const start = useCallback(
    (params: AskParams) => {
      cancel()
      setState(startedAsk)
      const program = askEvents(params).pipe(
        Stream.runForEach((ev) => Effect.sync(() => setState((s) => reduceAsk(s, ev)))),
        Effect.catchAll((e) =>
          Effect.sync(() =>
            setState((s) => ({ ...s, status: 'error', error: { code: 'client', message: e.message } })),
          ),
        ),
        // A stream that ends without done/error means the connection dropped mid-answer.
        Effect.tap(() =>
          Effect.sync(() =>
            setState((s) =>
              s.status === 'streaming'
                ? { ...s, status: 'error', error: { code: 'client', message: 'The connection closed before the answer finished.' } }
                : s,
            ),
          ),
        ),
      )
      fiber.current = Effect.runFork(program)
    },
    [cancel],
  )

  useEffect(() => cancel, [cancel])

  return { ...state, start, reset, cancel }
}
