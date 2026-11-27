import { useQuery } from '@tanstack/react-query'
import { fetchHealth } from '../api/client'

export function HelloPage() {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
  })

  return (
    <main className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-900">
      <div className="rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-semibold">RAG Playground</h1>
        {isLoading && <p className="mt-2 text-slate-500">Checking backend…</p>}
        {isError && (
          <p className="mt-2 text-red-600">Backend error: {String(error)}</p>
        )}
        {data && (
          <p className="mt-2 text-emerald-600" data-testid="health-message">
            {data.message} ({data.status})
          </p>
        )}
      </div>
    </main>
  )
}
