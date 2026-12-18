import { createContext, useContext, useState, useEffect } from 'react'
import client, { isServerWakingUp } from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const token = localStorage.getItem('anamnese_token')
    if (token) {
      client.get('/auth/me')
        .then(r => setUser(r.data))
        .catch(err => {
          // Servidor hibernado/acordando não invalida a sessão; só credencial recusada.
          if (!isServerWakingUp(err)) localStorage.removeItem('anamnese_token')
        })
        .finally(() => setLoading(false))
    } else {
      setLoading(false)
    }
  }, [])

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
    localStorage.removeItem('anamnese_token')
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ user, loading, loginWithGoogle, logout }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
