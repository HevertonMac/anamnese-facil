import axios from 'axios'

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

const client = axios.create({
  baseURL: BASE_URL,
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true, // cookie do refresh token (frontend e API em domínios diferentes)
})

client.interceptors.request.use((config) => {
  const token = localStorage.getItem('anamnese_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Renovação de sessão: o refresh token vive num cookie httpOnly (o JS nunca o vê). Várias
// requisições podem tomar 401 ao mesmo tempo; todas esperam a mesma renovação.
let refreshing = null

export function refreshSession() {
  if (!refreshing) {
    refreshing = axios
      .post(`${BASE_URL}/auth/refresh`, null, { withCredentials: true, timeout: 60000 })
      .then((r) => {
        localStorage.setItem('anamnese_token', r.data.access_token)
        return r.data
      })
      .finally(() => { refreshing = null })
  }
  return refreshing
}

export const SESSION_EXPIRED_EVENT = 'ausculta:session-expired'

const isAuthCall = (url = '') => url.includes('/auth/google') || url.includes('/auth/refresh') || url.includes('/auth/logout')

client.interceptors.response.use(
  (res) => res,
  async (err) => {
    const cfg = err.config
    if (err.response?.status !== 401 || !cfg || isAuthCall(cfg.url) || cfg._retried) {
      return Promise.reject(err)
    }
    if (!localStorage.getItem('anamnese_token')) return Promise.reject(err)
    try {
      const data = await refreshSession()
      cfg._retried = true
      cfg.headers.Authorization = `Bearer ${data.access_token}`
      return client(cfg)
    } catch (refreshErr) {
      // Só encerra a sessão se o servidor recusou a renovação; servidor acordando não é sessão expirada.
      if (refreshErr.response?.status === 401) {
        localStorage.removeItem('anamnese_token')
        window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
      }
      return Promise.reject(err)
    }
  }
)

// O Render (plano free) hiberna o backend; ao acordar, as primeiras requisições falham
// sem resposta (Network Error/CORS) ou com 502/503/504. Isso não é erro de credencial.
export function isServerWakingUp(err) {
  const s = err.response?.status
  return !err.response || s === 502 || s === 503 || s === 504
}

// Acorda o backend (GET /health, fora do prefixo /api/v1) sem bloquear a tela.
export function wakeServer() {
  const root = BASE_URL.replace(/\/api\/v1\/?$/, '')
  return axios.get(`${root}/health`, { timeout: 90000 }).catch(() => {})
}

export default client
