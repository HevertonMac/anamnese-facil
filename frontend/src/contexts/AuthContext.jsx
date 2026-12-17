import { createContext, useContext, useState, useEffect } from 'react'
import client from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const token = localStorage.getItem('anamnese_token')
    if (token) {
      client.get('/auth/me')
        .then(r => setUser(r.data))
        .catch(() => localStorage.removeItem('anamnese_token'))
        .finally(() => setLoading(false))
    } else {
      setLoading(false)
    }
  }, [])

  // Retorna { status, user }. Só guarda sessão quando a conta está ativa;
  // pendente/rejeitada/desativada volta sem token para a tela mostrar o aviso.
  async function loginWithGoogle(idToken, requestedRole) {
    const { data } = await client.post('/auth/google', {
      id_token: idToken,
      requested_role: requestedRole || null,
    })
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
