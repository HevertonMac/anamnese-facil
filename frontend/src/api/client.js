import axios from 'axios'

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1'

const client = axios.create({
  baseURL: BASE_URL,
  headers: { 'Content-Type': 'application/json' },
})

client.interceptors.request.use((config) => {
  const token = localStorage.getItem('anamnese_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

client.interceptors.response.use(
  (res) => res,
  (err) => {
    // 401 no próprio login com Google é erro de credencial, não sessão expirada
    if (err.response?.status === 401 && !err.config?.url?.includes('/auth/google')) {
      localStorage.removeItem('anamnese_token')
      window.location.href = '/login'
    }
    return Promise.reject(err)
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
