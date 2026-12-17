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

export default client
