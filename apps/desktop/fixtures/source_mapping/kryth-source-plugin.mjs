/**
 * JSX source annotations for the source-mapping fixture.
 *
 * Adds `data-kryth-source="<absolute file>:<line>:<column>"` to every JSX
 * element at transform time. The plugin runs for the dev server and for
 * production builds, so the desktop inspector can resolve JSX source without
 * React's development-only `_debugSource`. It is opt-in: only projects that add
 * this plugin get the attributes.
 *
 * The path is absolute so the desktop app can validate it against the opened
 * workspace without guessing a project root. Set `relative: true` to emit a
 * path relative to `root` instead when the dev server root is the workspace.
 *
 * Uses the TypeScript parser (already a project dependency) instead of Babel,
 * because this workspace has no Babel toolchain.
 */
import path from 'node:path'
import ts from 'typescript'

const ATTR = 'data-kryth-source'

export function krythSourceAnnotations({ root, relative = false }) {
  const rootDir = path.resolve(root)
  return {
    name: 'kryth-source-annotations',
    enforce: 'pre',
    transform(code, id) {
      const file = id.split('?')[0]
      if (!/\.(t|j)sx$/.test(file)) return null
      if (file.includes('node_modules')) return null

      const source = ts.createSourceFile(
        file,
        code,
        ts.ScriptTarget.Latest,
        true,
        ts.ScriptKind.TSX
      )
      const inserts = []

      const visit = (node) => {
        const opening =
          ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node) ? node : null
        if (opening) {
          const already = opening.attributes.properties.some(
            (prop) => prop.name && prop.name.getText(source) === ATTR
          )
          if (!already) {
            const position = source.getLineAndCharacterOfPosition(
              opening.getStart(source)
            )
            const filePart = relative
              ? file.split(path.sep).join('/').replace(rootDir.split(path.sep).join('/') + '/', '')
              : file.split(path.sep).join('/')
            const value = `${filePart}:${position.line + 1}:${position.character + 1}`
            inserts.push({
              pos: opening.tagName.end,
              text: ` ${ATTR}="${value}"`,
            })
          }
        }
        ts.forEachChild(node, visit)
      }
      visit(source)
      if (!inserts.length) return null

      inserts.sort((a, b) => b.pos - a.pos)
      let output = code
      for (const insert of inserts) {
        output = output.slice(0, insert.pos) + insert.text + output.slice(insert.pos)
      }
      return { code: output, map: null }
    },
  }
}
