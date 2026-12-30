import { useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import GoogleSignInButton from './GoogleSignInButton'

// Aparece quando a renovação da sessão falha. Não troca de página: o que o usuário estava
// digitando continua na tela, e basta entrar de novo para seguir.
export default function SessionExpiredModal() {
  const { sessionExpired, resumeSession, logout } = useAuth()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!sessionExpired) return null

  async function onCredential(idToken) {
    setError('')
    setBusy(true)
    try {
      const ok = await resumeSession(idToken)
      if (!ok) setError('Não foi possível retomar a sessão com esta conta.')
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível entrar. Tente novamente.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div role="alertdialog" aria-modal="true" aria-labelledby="sess-exp-title"
      style={{ position: 'fixed', inset: 0, background: 'rgba(15,23,42,.55)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
      <div className="login-card" style={{ maxWidth: 380 }}>
        <h2 id="sess-exp-title" style={{ marginTop: 0, fontSize: 18 }}>Sua sessão expirou</h2>
        <p style={{ color: '#475569', fontSize: 14 }}>
          Entre novamente para continuar. O que você estava escrevendo foi mantido nesta tela.
        </p>
        {error && <div className="alert alert-error">{error}</div>}
        <GoogleSignInButton onCredential={onCredential} style={{ opacity: busy ? 0.5 : 1, margin: '12px 0' }} />
        <button className="btn" type="button" onClick={logout} style={{ width: '100%' }}>Sair</button>
      </div>
    </div>
  )
}
