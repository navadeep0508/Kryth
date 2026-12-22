/**
 * Build a real CSS source map for the fixture bundle.
 *
 * Vite 8 does not emit CSS source maps for production builds, so this plugin
 * derives them from data that actually exists:
 *   - the emitted, final CSS text (after minification),
 *   - the authored CSS files under `src/`,
 *   - real rule positions found by scanning both texts.
 *
 * A mapping is emitted only when exactly one authored rule matches the
 * generated selector and media condition. Generated Tailwind utilities have no
 * authored rule, so they get no mapping instead of a guessed one.
 */
import fs from 'node:fs'
import path from 'node:path'

const BASE64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'

function vlqEncode(value) {
  let vlq = value < 0 ? (-value << 1) | 1 : value << 1
  let output = ''
  do {
    let digit = vlq & 31
    vlq >>>= 5
    if (vlq > 0) digit |= 32
    output += BASE64[digit]
  } while (vlq > 0)
  return output
}

function lineColumnAt(text, index) {
  const before = text.slice(0, index)
  const lines = before.split('\n')
  return { line: lines.length, column: lines[lines.length - 1].length + 1 }
}

function skipString(text, index) {
  const quote = text[index]
  let i = index + 1
  while (i < text.length) {
    if (text[i] === '\\') {
      i += 2
      continue
    }
    if (text[i] === quote) return i + 1
    i += 1
  }
  return text.length
}

/** Scan real CSS text for rule preludes, positions and media context. */
function parseRules(text) {
  const rules = []
  const frames = []
  let preludeStart = 0
  let i = 0
  const currentMedia = () => {
    for (let f = frames.length - 1; f >= 0; f -= 1) {
      if (frames[f].media) return frames[f].media
    }
    return null
  }
  while (i < text.length) {
    const ch = text[i]
    if (ch === '/' && text[i + 1] === '*') {
      const end = text.indexOf('*/', i + 2)
      i = end === -1 ? text.length : end + 2
      continue
    }
    if (ch === '"' || ch === "'") {
      i = skipString(text, i)
      continue
    }
    if (ch === '{') {
      const raw = text.slice(preludeStart, i)
      const leading = raw.length - raw.trimStart().length
      const prelude = raw.trim().replace(/\s+/g, ' ')
      if (prelude.startsWith('@')) {
        const name = prelude.split(' ')[0].toLowerCase()
        const conditional =
          name === '@media' || name === '@supports' || name === '@container' || name === '@layer'
        const media = name === '@media' ? normalizeMedia(prelude.slice(6).trim()) : null
        frames.push(conditional ? { media: media || currentMedia() } : { media: null })
      } else if (prelude) {
        const { line, column } = lineColumnAt(text, preludeStart + leading)
        rules.push({ selector: prelude, line, column, media: currentMedia() })
        frames.push({ media: null })
      } else {
        frames.push({ media: null })
      }
      preludeStart = i + 1
    } else if (ch === '}') {
      frames.pop()
      preludeStart = i + 1
    } else if (ch === ';') {
      preludeStart = i + 1
    }
    i += 1
  }
  return rules
}

function normalizeMedia(media) {
  if (!media) return null
  return media
    .replace(/\s+/g, '')
    .replace(/max-width:/gi, 'width<=')
    .replace(/min-width:/gi, 'width>=')
    .replace(/max-height:/gi, 'height<=')
    .replace(/min-height:/gi, 'height>=')
}

function stripModulePrefix(selector) {
  return selector
    .replace(/\.kryth_[A-Za-z0-9_-]+__([A-Za-z0-9-]+)/g, '.$1')
    .replace(/\._([A-Za-z0-9-]+)_[A-Za-z0-9_-]*_\d+/g, '.$1')
}

function encodeMappings(entries, sourceCount) {
  const byLine = new Map()
  for (const entry of entries) {
    if (!byLine.has(entry.genLine)) byLine.set(entry.genLine, [])
    byLine.get(entry.genLine).push(entry)
  }
  const maxLine = entries.reduce((max, entry) => Math.max(max, entry.genLine), -1)
  const lines = []
  let prevSrc = 0
  let prevOrigLine = 0
  let prevOrigCol = 0
  for (let lineIndex = 0; lineIndex <= maxLine; lineIndex += 1) {
    const lineEntries = (byLine.get(lineIndex) ?? []).slice().sort((a, b) => a.genCol - b.genCol)
    let prevGenCol = 0
    const segments = []
    for (const entry of lineEntries) {
      if (entry.unmapped) {
        // One-field segment: no original mapping from here on. This bounds the
        // previous mapping so an unmapped rule never inherits it.
        segments.push(vlqEncode(entry.genCol - prevGenCol))
        prevGenCol = entry.genCol
        continue
      }
      if (entry.sourceIndex < 0 || entry.sourceIndex >= sourceCount) continue
      segments.push(
        vlqEncode(entry.genCol - prevGenCol) +
          vlqEncode(entry.sourceIndex - prevSrc) +
          vlqEncode(entry.origLine - prevOrigLine) +
          vlqEncode(entry.origCol - prevOrigCol)
      )
      prevGenCol = entry.genCol
      prevSrc = entry.sourceIndex
      prevOrigLine = entry.origLine
      prevOrigCol = entry.origCol
    }
    lines.push(segments.join(','))
  }
  return lines.join(';')
}

function collectCssSources(root) {
  const out = []
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue
      const full = path.join(dir, entry.name)
      if (entry.isDirectory()) walk(full)
      else if (/\.css$/i.test(entry.name)) out.push(full)
    }
  }
  walk(path.join(root, 'src'))
  return out
}

export function krythCssSourceMaps({ root }) {
  const rootDir = path.resolve(root)
  let logger = null
  return {
    name: 'kryth-css-source-maps',
    apply: 'build',
    enforce: 'post',
    configResolved(config) {
      logger = config.logger
    },
    generateBundle(_options, bundle) {
      const sourceFiles = collectCssSources(rootDir)
      if (sourceFiles.length === 0) return
      const sources = sourceFiles.map((file) => file.split(path.sep).join('/'))
      const sourceContents = sourceFiles.map((file) => fs.readFileSync(file, 'utf-8'))

      const authored = []
      const ambiguous = new Set()
      sourceFiles.forEach((file, sourceIndex) => {
        for (const rule of parseRules(sourceContents[sourceIndex])) {
          authored.push({ ...rule, sourceIndex, file })
        }
      })
      const bySelector = new Map()
      for (const rule of authored) {
        const key = `${rule.media ?? ''}\u0000${rule.selector}`
        if (!bySelector.has(key)) bySelector.set(key, [])
        bySelector.get(key).push(rule)
      }
      for (const [key, list] of bySelector) {
        if (list.length > 1) ambiguous.add(key)
      }

      for (const [fileName, asset] of Object.entries(bundle)) {
        if (asset.type !== 'asset' || !fileName.endsWith('.css')) continue
        const cssText = String(asset.source)
        const generatedRules = parseRules(cssText)
        const entries = []
        let mappedCount = 0
        for (const rule of generatedRules) {
          const candidates = [rule.selector]
          const stripped = stripModulePrefix(rule.selector)
          if (stripped !== rule.selector) candidates.push(stripped)
          let mapped = false
          let didMap = false
          for (const selector of candidates) {
            const key = `${rule.media ?? ''}\u0000${selector}`
            const matches = bySelector.get(key)
            if (!matches || matches.length !== 1 || ambiguous.has(key)) continue
            const source = matches[0]
            entries.push({
              genLine: rule.line - 1,
              genCol: rule.column - 1,
              sourceIndex: source.sourceIndex,
              origLine: source.line - 1,
              origCol: source.column - 1,
            })
            mapped = true
            didMap = true
            break
          }
          if (didMap) mappedCount += 1
          if (!mapped) {
            entries.push({ genLine: rule.line - 1, genCol: rule.column - 1, unmapped: true })
          }
        }

        const map = {
          version: 3,
          file: path.basename(fileName),
          sources,
          sourcesContent: sourceContents,
          names: [],
          mappings: encodeMappings(entries, sources.length),
        }
        const mapFileName = `${fileName}.map`
        this.emitFile({
          type: 'asset',
          fileName: mapFileName,
          source: JSON.stringify(map),
        })
        asset.source = `${cssText}\n/*# sourceMappingURL=${path.basename(mapFileName)} */\n`
        if (logger) {
          logger.info(
            `[kryth-css-source-maps] ${fileName}: ${mappedCount} mapped rules of ${generatedRules.length}, ${ambiguous.size} ambiguous selectors skipped`
          )
        }
      }
    },
  }
}
