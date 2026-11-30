// D6: the API key lives only in this browser. It is sent per request and never persisted server-side.
export type ProviderId = 'openai_compatible' | 'anthropic'

export interface LlmSettings {
  provider: ProviderId
  baseUrl: string
  model: string
  apiKey: string
}

const STORAGE_KEY = 'rag-playground.llm'

export const DEFAULT_SETTINGS: LlmSettings = {
  provider: 'openai_compatible',
  baseUrl: 'https://api.openai.com/v1',
  model: '',
  apiKey: '',
}

export function loadSettings(): LlmSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_SETTINGS
    const parsed = JSON.parse(raw) as Partial<LlmSettings>
    return {
      provider: parsed.provider === 'anthropic' ? 'anthropic' : 'openai_compatible',
      baseUrl: typeof parsed.baseUrl === 'string' ? parsed.baseUrl : DEFAULT_SETTINGS.baseUrl,
      model: typeof parsed.model === 'string' ? parsed.model : '',
      apiKey: typeof parsed.apiKey === 'string' ? parsed.apiKey : '',
    }
  } catch {
    return DEFAULT_SETTINGS
  }
}

export function saveSettings(s: LlmSettings): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(s))
  } catch {
    // Storage unavailable (private mode / blocked): settings just won't persist.
  }
}

export function clearSettings(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}
