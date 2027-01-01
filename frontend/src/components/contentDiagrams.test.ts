/// <reference types="node" />
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

import mermaid from 'mermaid'
import { expect, it } from 'vitest'

// Every diagram in the content packs, so a typo fails CI instead of showing up in a lesson.
const contentDir = resolve(process.cwd(), '../backend/app/content')

const diagrams = readdirSync(contentDir, { withFileTypes: true })
  .filter((d) => existsSync(join(contentDir, d.name, 'pack.yaml')))
  .flatMap((d) => {
    const yaml = readFileSync(join(contentDir, d.name, 'pack.yaml'), 'utf8')
    return [...yaml.matchAll(/^( *)```mermaid\n([\s\S]*?)^ *```$/gm)].map((m) => {
      const chart = (m[2] ?? '').replaceAll(new RegExp(`^${m[1]}`, 'gm'), '').trim()
      return { pack: d.name, name: /accTitle: (.*)/.exec(chart)?.[1] ?? chart, chart }
    })
  })

it('finds the diagrams', () => expect(diagrams.length).toBeGreaterThan(0))

it.each(diagrams)('$pack: "$name" is valid and has a title', async ({ chart }) => {
  expect(chart).toMatch(/^\s*accTitle: \S/m)
  await expect(mermaid.parse(chart)).resolves.toBeTruthy()
})
