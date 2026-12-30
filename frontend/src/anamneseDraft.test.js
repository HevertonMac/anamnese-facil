import { describe, expect, it } from 'vitest'
import { changedSince, pickDraft } from './anamneseDraft'

const server = { queixa_principal: 'servidor', identificacao: 'Ana' }

describe('pickDraft', () => {
  it('usa o servidor quando não há cópia local', () => {
    expect(pickDraft(server, '2026-12-30T10:00:00Z', null)).toEqual({ fields: server, fromLocal: false })
  })
  it('usa a cópia local quando é mais nova que o servidor', () => {
    const local = { ts: new Date('2026-12-30T11:00:00Z').getTime(), fields: { queixa_principal: 'local' } }
    const r = pickDraft(server, '2026-12-30T10:00:00Z', local)
    expect(r.fromLocal).toBe(true)
    expect(r.fields).toEqual({ queixa_principal: 'local', identificacao: 'Ana' })
  })
  it('ignora a cópia local mais antiga que o servidor', () => {
    const local = { ts: new Date('2026-12-30T09:00:00Z').getTime(), fields: { queixa_principal: 'velha' } }
    expect(pickDraft(server, '2026-12-30T10:00:00Z', local).fromLocal).toBe(false)
  })
  it('usa a local se o servidor nunca salvou', () => {
    expect(pickDraft({}, null, { ts: 1, fields: { a: 'x' } }).fromLocal).toBe(true)
  })
})

describe('changedSince', () => {
  it('sem envio anterior não há alteração pendente', () => {
    expect(changedSince(null, { a: 'x' })).toBe(false)
  })
  it('detecta diferença e trata vazio como igual', () => {
    expect(changedSince({ a: 'x', b: '' }, { a: 'x' })).toBe(false)
    expect(changedSince({ a: 'x' }, { a: 'y' })).toBe(true)
  })
})
