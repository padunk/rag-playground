import { expect, test } from '@playwright/test'
import { makePdf } from './pdf'

// Real browser, real Caddy + FastAPI, real local embeddings and Chroma. Only the paid LLM is stubbed
// by the fake-llm service (D22). Add edge cases (caps, bad key, empty retrieval) as sibling specs.
const QUESTION = 'Which rocket carried Apollo to the Moon?'
const FAKE_BASE_URL = 'http://fake-llm:8000/v1'

const PDF_LINES = [
  'The Saturn V rocket carried the Apollo spacecraft to the Moon.',
  'It was built by NASA and flew thirteen times between 1967 and 1973.',
  'Bread needs flour, water, salt and yeast. The dough rises before baking.',
  'Sourdough uses a wild yeast starter instead of commercial yeast.',
  'The Mediterranean diet favours olive oil, vegetables and fish.',
  'Coffee beans are roasted at high temperature to develop flavour.',
]

test('upload → chunk preview → ask → score → compare', async ({ page }) => {
  await page.goto('/')

  // 1. Upload a PDF.
  await page.locator('input[type=file]').setInputFiles({
    name: 'apollo.pdf',
    mimeType: 'application/pdf',
    buffer: makePdf(PDF_LINES),
  })
  await expect(page.getByTestId('files-list')).toContainText('apollo.pdf')

  // 2. Chunk preview reacts to the knobs.
  await expect(page.getByTestId('chunk-stats')).toBeVisible()
  const stats = page.getByTestId('chunk-stats')
  const chunkCount = async () => Number((await stats.textContent())?.match(/(\d+) chunks/)?.[1] ?? 0)
  const defaults = await chunkCount() // chunks at the default knobs, read before touching them
  await page.getByLabel('Overlap (characters)').fill('20')
  await page.getByLabel('Chunk size (characters)').fill('120') // smaller chunks => strictly more of them
  await expect.poll(chunkCount).toBeGreaterThan(defaults)
  await expect(page.getByTestId('chunk-segment').first()).toBeVisible()

  // 3. Embed & index (real fastembed + Chroma; first run downloads the model).
  await page.getByRole('button', { name: 'Embed & index' }).click()
  await expect(page.getByTestId('index-count')).toContainText('vectors indexed', { timeout: 240_000 })

  // 4. Point at the fake LLM and ask: trace first, then the streamed answer.
  await page.getByLabel('Model').fill('fake-model')
  await page.getByLabel(/Base URL/).fill(FAKE_BASE_URL)
  await page.getByLabel('API key').fill('sk-e2e-not-a-real-key')
  await page.getByLabel('Question').fill(QUESTION)
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.getByTestId('trace-hit').first()).toBeVisible()
  await expect(page.getByTestId('answer-text')).toContainText('Fake answer: the Saturn V rocket carried Apollo')
  await expect(page.getByTestId('run-item')).toHaveCount(1)

  // 5. Second run with a different top-k, so the compare has something to show.
  await page.getByLabel('Top-k').fill('2')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.getByTestId('run-item')).toHaveCount(2)
  await expect(page.getByTestId('answer-text')).toContainText('Fake answer')

  // 6. Score the newest run (explicit, opt-in) with the same fake provider as judge.
  const newest = page.getByTestId('run-item').first()
  await newest.getByRole('button', { name: 'Score this run' }).click()
  await expect(newest.getByTestId('scores')).toContainText('Faithfulness: 1.00')
  await expect(newest.getByTestId('scores')).toContainText('Context relevance: 0.50')

  // 7. Compare the two runs side by side.
  const items = page.getByTestId('run-item')
  await items.nth(0).getByRole('checkbox').check()
  await items.nth(1).getByRole('checkbox').check()
  const compare = page.getByTestId('run-compare')
  await expect(compare).toBeVisible()
  await expect(compare.getByTestId('delta-count')).toContainText('1 changed')
  await expect(compare.getByTestId('run-col-A')).toContainText('Run A')
  await expect(compare.getByTestId('run-col-B')).toContainText('Run B')
  await expect(compare.getByTestId('run-answer-A')).toContainText('Fake answer')
  await expect(compare.getByTestId('run-answer-B')).toContainText('Fake answer')
})
