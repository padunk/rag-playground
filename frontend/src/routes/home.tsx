import { HelloPage } from './hello'
import { UploadPanel } from './upload'
import { ChunkPreviewPanel } from './chunk-preview'

export function HomePage() {
  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto flex max-w-xl flex-col gap-6 px-4 py-10">
        <HelloPage />
        <UploadPanel />
        <ChunkPreviewPanel />
      </div>
    </main>
  )
}
