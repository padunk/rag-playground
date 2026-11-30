import { clearSettings, type LlmSettings, type ProviderId } from './llm-settings'

interface Props {
  value: LlmSettings
  onChange: (next: LlmSettings) => void
}

export function LlmSettingsForm({ value, onChange }: Props) {
  const set = <K extends keyof LlmSettings>(key: K, v: LlmSettings[K]) =>
    onChange({ ...value, [key]: v })

  return (
    <fieldset className="mt-4 rounded-md border border-slate-200 p-3 text-sm">
      <legend className="px-1 font-medium">Your LLM (bring your own key)</legend>
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1">
          <span>Provider</span>
          <select
            value={value.provider}
            onChange={(e) => set('provider', e.target.value as ProviderId)}
            className="rounded-md border border-slate-300 px-2 py-1"
          >
            <option value="openai_compatible">OpenAI-compatible</option>
            <option value="anthropic">Anthropic</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span>Model</span>
          <input
            value={value.model}
            onChange={(e) => set('model', e.target.value)}
            placeholder="e.g. gpt-4o-mini"
            className="rounded-md border border-slate-300 px-2 py-1"
          />
        </label>
        {value.provider === 'openai_compatible' && (
          <label className="col-span-2 flex flex-col gap-1">
            <span>Base URL (OpenAI, OpenRouter, Ollama, LM Studio, vLLM…)</span>
            <input
              value={value.baseUrl}
              onChange={(e) => set('baseUrl', e.target.value)}
              className="rounded-md border border-slate-300 px-2 py-1 font-mono"
            />
          </label>
        )}
        <label className="col-span-2 flex flex-col gap-1">
          <span>API key</span>
          <input
            type="password"
            autoComplete="off"
            value={value.apiKey}
            onChange={(e) => set('apiKey', e.target.value)}
            className="rounded-md border border-slate-300 px-2 py-1 font-mono"
          />
        </label>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        Your key is stored only in this browser. When you ask a question it is sent to this
        app&apos;s server, held in memory just long enough to call your provider, and never saved
        or logged. It does pass through the server on its way to the provider.
      </p>
      <button
        type="button"
        onClick={() => {
          clearSettings()
          onChange({ ...value, apiKey: '' })
        }}
        className="mt-2 text-xs text-slate-600 underline"
      >
        Forget my key
      </button>
    </fieldset>
  )
}
