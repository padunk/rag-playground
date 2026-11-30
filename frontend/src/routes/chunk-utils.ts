export type Boundary = { index: number; start: number; end: number }

export type Segment = {
  start: number
  end: number
  chunks: number[]
}

export const DEFAULT_SEPARATORS_TEXT = '\\n\\n\n\\n\n \n'

export function decodeEscapes(line: string): string {
  return line.replace(/\\(n|t|r|\\)/g, (_, c: string) =>
    c === 'n' ? '\n' : c === 't' ? '\t' : c === 'r' ? '\r' : '\\',
  )
}

export function parseSeparators(text: string): string[] {
  const lines = text.split('\n').map(decodeEscapes)
  while (lines.length > 0 && lines[lines.length - 1] === '') lines.pop()
  return lines
}

export function validateKnobs(chunkSize: number, overlap: number): string | null {
  if (!Number.isInteger(chunkSize) || chunkSize < 1) return 'Chunk size must be at least 1.'
  if (!Number.isInteger(overlap) || overlap < 0) return 'Overlap must be 0 or more.'
  if (overlap >= chunkSize) return 'Overlap must be smaller than chunk size.'
  return null
}

export function buildSegments(chunks: Boundary[]): Segment[] {
  const points = new Set<number>()
  for (const c of chunks) {
    points.add(c.start)
    points.add(c.end)
  }
  const sorted = [...points].sort((a, b) => a - b)
  const out: Segment[] = []
  for (let i = 0; i < sorted.length - 1; i++) {
    const start = sorted[i]
    const end = sorted[i + 1]
    const covering = chunks.filter((c) => c.start <= start && c.end >= end).map((c) => c.index)
    if (covering.length > 0) out.push({ start, end, chunks: covering })
  }
  return out
}

// The backend reports offsets in Unicode code points; JS strings index by UTF-16 code units.
// Slice by code point so highlights stay aligned when the text contains astral characters (emoji).
export function makeSlicer(text: string): (start: number, end: number) => string {
  if (!/[\ud800-\udbff]/.test(text)) return (start, end) => text.slice(start, end)
  const points = Array.from(text)
  return (start, end) => points.slice(start, end).join('')
}
