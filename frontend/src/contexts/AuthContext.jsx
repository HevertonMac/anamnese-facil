import { createContext, useContext, useState, useEffect, useRef } from 'react'
import client, { isServerWakingUp, refreshSession, SESSION_EXPIRED_EVENT } from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  const [sessionExpired, setSessionExpired] = useState(false)
  const userRef = useRef(null)
  userRef.current = user

  useEffect(() => {
    const token = localStorage.getItem('anamnese_token')
    // Sem access token (ou já vencido) o cookie de renovação ainda pode manter a sessão.
    const start = token
      ? client.get('/auth/me').then(r => setUser(r.data))
      : refreshSession().then(d => setUser(d.user))
    start
      .catch(err => {
        // Servidor hibernado/acordando não invalida a sessão; só credencial recusada.
        if (!isServerWakingUp(err) && token) localStorage.removeItem('anamnese_token')
      })
      .finally(() => setLoading(false))
  }, [])

  // Renovação falhou no meio do uso: avisa sem sair da página (preserva o que está digitado).
  useEffect(() => {
    function onExpired() {
      if (userRef.current) setSessionExpired(true)
      else setUser(null)
    }
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired)
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired)
  }, [])

  // Nova entrada pelo modal. Se for outra conta, recarrega para não misturar dados.
  async function resumeSession(idToken) {
    const data = await loginWithGoogle(idToken, null)
    if (data.status !== 'active' || !data.access_token) return false
    if (userRef.current && data.user.id !== userRef.current.id) {
      window.location.href = '/'
      return true
    }
    setSessionExpired(false)
    return true
  }

  // Retorna { status, user }. Só guarda sessão quando a conta está ativa;
  // pendente/rejeitada/desativada volta sem token para a tela mostrar o aviso.
  async function loginWithGoogle(idToken, requestedRole) {
    const payload = { id_token: idToken, requested_role: requestedRole || null }
    let data
    // Backend hibernado: tenta de novo enquanto ele acorda (~1 min no Render free).
    for (let attempt = 0; ; attempt++) {
      try {
        ;({ data } = await client.post('/auth/google', payload, { timeout: 60000 }))
        break
      } catch (err) {
        if (!isServerWakingUp(err) || attempt >= 3) throw err
        await new Promise(res => setTimeout(res, 4000))
      }
    }
    if (data.status === 'active' && data.access_token) {
      localStorage.setItem('anamnese_token', data.access_token)
      setUser(data.user)
    }
    return data
  }

  function logout() {
    client.post('/auth/logout').catch(() => {}) // revoga o refresh token; falha de rede não impede sair
    localStorage.removeItem('anamnese_token')
    setSessionExpired(false)
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ user, loading, loginWithGoogle, logout, sessionExpired, resumeSession }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
