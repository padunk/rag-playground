import type { AskEvent, AskTrace } from '../api/ask'

export interface AskState {
  status: 'idle' | 'streaming' | 'done' | 'error'
  trace: AskTrace | null
  answer: string
  runId: string | null
  error: { code: string; message: string } | null
}

export const idleAsk: AskState = { status: 'idle', trace: null, answer: '', runId: null, error: null }
export const startedAsk: AskState = { ...idleAsk, status: 'streaming' }

export function reduceAsk(state: AskState, ev: AskEvent): AskState {
  switch (ev.event) {
    case 'trace':
      return { ...state, trace: ev.data }
    case 'token':
      return { ...state, answer: state.answer + ev.data.text }
    case 'run':
      return { ...state, runId: ev.data.run_id }
    case 'done':
      return { ...state, status: 'done' }
    case 'error':
      return { ...state, status: 'error', error: ev.data }
  }
}
