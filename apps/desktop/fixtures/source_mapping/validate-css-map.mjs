/**
 * Validate the fixture's production CSS source map against authored CSS.
 *
 * For selected authored rules it checks that the decoded VLQ mapping resolves
 * to the authored file and that the reported line contains the selector. It
 * also checks that a generated Tailwind utility has no mapping at all.
 *
 * Run after `npm run fixture:build`:
 *   node fixtures/source_mapping/validate-css-map.mjs
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('.', import.meta.url))
const distAssets = path.join(root, 'dist', 'assets')
const BASE64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'

function decodeVlq(segment) {
  const values = []
  let value = 0
  let shift = 0
  for (const ch of segment) {
    const digit = BASE64.indexOf(ch)
    if (digit === -1) throw new Error(`invalid VLQ char '${ch}'`)
    value += (digit & 31) * 2 ** shift
    if (digit & 32) {
      shift += 5
      continue
    }
    values.push(value & 1 ? -Math.floor(value / 2) : Math.floor(value / 2))
    value = 0
    shift = 0
  }
  return values
}

function decodeMappings(mappings) {
  const lines = []
  let src = 0
  let origLine = 0
  let origCol = 0
  for (const rawLine of mappings.split(';')) {
    const segments = []
    let genCol = 0
    for (const raw of rawLine.split(',')) {
      if (!raw) continue
      const f = decodeVlq(raw)
      genCol += f[0]
      if (f.length === 1) {
        segments.push({ genCol, unmapped: true })
        continue
      }
      src += f[1]
      origLine += f[2]
      origCol += f[3]
      segments.push({ genCol, src, origLine, origCol })
    }
    lines.push(segments)
  }
  return lines
}

function findPosition(text, selector) {
  let index = text.indexOf(selector)
  while (index !== -1) {
    const before = index === 0 ? '' : text[index - 1]
    const after = text[index + selector.length] ?? ''
    if ((before === '' || /[\s{};,]/.test(before)) && (after === '' || /[\s{,:]/.test(after))) {
      const lines = text.slice(0, index).split('\n')
      return { line: lines.length, column: lines[lines.length - 1].length + 1 }
    }
    index = text.indexOf(selector, index + 1)
  }
  return null
}

function lookup(lines, generated) {
  let best = null
  for (const segment of lines[generated.line - 1] ?? []) {
    if (segment.genCol > generated.column - 1) break
    best = segment.unmapped ? null : segment
  }
  return best
}

const cssFile = fs.readdirSync(distAssets).find((name) => name.endsWith('.css'))
if (!cssFile) throw new Error('no built CSS found; run npm run fixture:build')
const cssText = fs.readFileSync(path.join(distAssets, cssFile), 'utf8')
const mapFile = `${cssFile}.map`
const mapPath = path.join(distAssets, mapFile)
if (!fs.existsSync(mapPath)) throw new Error(`missing source map: ${mapFile}`)
const map = JSON.parse(fs.readFileSync(mapPath, 'utf8'))
if (map.version !== 3) throw new Error(`unexpected map version ${map.version}`)
if (!Array.isArray(map.sourcesContent) || map.sourcesContent.length !== map.sources.length) {
  throw new Error('sourcesContent is missing or does not match sources')
}
const lines = decodeMappings(map.mappings)

const cases = [
  { selector: '.external-card', file: 'src/theme.css', authored: '.external-card' },
  { selector: '.responsive-title', file: 'src/theme.css', authored: '.responsive-title' },
  { selector: '.external-card h3', file: 'src/theme.css', authored: '.external-card h3' },
  {
    selector: '.kryth_Hero-module__hero',
    authored: '.hero',
    file: 'src/Hero.module.css',
  },
  {
    selector: '.kryth_Hero-module__title',
    authored: '.title',
    file: 'src/Hero.module.css',
  },
  {
    selector: '.kryth_Hero-module__badge',
    authored: '.badge',
    file: 'src/Hero.module.css',
  },
]

const results = []
let failures = 0
for (const testCase of cases) {
  const generated = findPosition(cssText, testCase.selector)
  if (!generated) {
    failures += 1
    results.push({ selector: testCase.selector, error: 'selector not found in generated CSS' })
    continue
  }
  const best = lookup(lines, generated)
  if (!best) {
    failures += 1
    results.push({ selector: testCase.selector, generated, error: 'no mapping at generated position' })
    continue
  }
  const source = map.sources[best.src]
  const sourceLines = map.sourcesContent[best.src].split('\n')
  const lineText = sourceLines[best.origLine] ?? ''
  const ok =
    source.replace(/\\/g, '/').endsWith(`/${testCase.file}`) &&
    lineText.includes(testCase.authored)
  if (!ok) failures += 1
  results.push({
    selector: testCase.selector,
    generated: `${generated.line}:${generated.column}`,
    original: `${path.basename(source)}:${best.origLine + 1}:${best.origCol + 1}`,
    lineText: lineText.trim(),
    ok,
  })
}

// A generated Tailwind utility must not inherit an authored mapping.
const tailwind = findPosition(cssText, '.px-4')
const tailwindMapping = tailwind ? lookup(lines, tailwind) : 'selector-missing'
const tailwindOk = tailwindMapping === null
if (!tailwindOk) failures += 1

console.log(
  JSON.stringify(
    {
      cssFile,
      mapFile,
      sources: map.sources,
      mappedRecords: map.mappings.split(';').length,
      results,
      tailwindUtility: {
        generated: tailwind,
        mapping: tailwindMapping,
        ok: tailwindOk,
      },
      failures,
    },
    null,
    2
  )
)
if (failures > 0) {
  console.error(`${failures} CSS source-map checks failed`)
  process.exit(1)
}
console.log(`All ${cases.length} authored CSS rules mapped; Tailwind utility has no mapping.`)
