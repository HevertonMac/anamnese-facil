import { beforeEach, describe, expect, it, vi } from 'vitest'

// Sem navegador: localStorage e window mínimos, e o axios substituído (nenhuma chamada real).
const post = vi.fn()
vi.mock('axios', () => {
  const instance = { interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } } }
  return { default: { create: () => instance, post, get: vi.fn() } }
})

beforeEach(() => {
  const store = {}
  globalThis.localStorage = {
    getItem: k => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v) },
    removeItem: k => { delete store[k] },
  }
  post.mockReset()
  vi.resetModules()
})

describe('refreshSession', () => {
  it('várias renovações simultâneas viram uma única chamada', async () => {
    post.mockResolvedValue({ data: { access_token: 'novo', user: { id: '1' } } })
    const { refreshSession } = await import('./client')
    const [a, b, c] = await Promise.all([refreshSession(), refreshSession(), refreshSession()])
    expect(post).toHaveBeenCalledTimes(1)
    expect(a).toBe(b)
    expect(c.access_token).toBe('novo')
    expect(localStorage.getItem('anamnese_token')).toBe('novo')
  })

  it('depois de terminar, uma nova renovação chama o servidor de novo', async () => {
    post.mockResolvedValue({ data: { access_token: 't', user: {} } })
    const { refreshSession } = await import('./client')
    await refreshSession()
    await refreshSession()
    expect(post).toHaveBeenCalledTimes(2)
  })

  it('envia o cookie (withCredentials) e rejeita quando o servidor recusa', async () => {
    post.mockRejectedValue({ response: { status: 401 } })
    const { refreshSession } = await import('./client')
    await expect(refreshSession()).rejects.toBeTruthy()
    expect(post.mock.calls[0][2].withCredentials).toBe(true)
  })
})
