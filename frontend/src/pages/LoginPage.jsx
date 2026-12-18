import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { ROLE_LABELS } from '../roles'
import { isServerWakingUp, wakeServer } from '../api/client'

const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID
const REQUESTABLE = ['student', 'teacher', 'coordinator', 'admin']

// Mensagens para contas que ainda não entram na plataforma
const STATUS_MESSAGES = {
  pending: ['alert-warn', 'Sua solicitação de acesso foi enviada e aguarda aprovação. Volte a entrar quando for aprovada.'],
  rejected: ['alert-error', 'Sua solicitação de acesso foi recusada. Procure a coordenação do curso.'],
  disabled: ['alert-error', 'Sua conta está desativada. Procure a coordenação do curso.'],
  norole: ['alert-error', 'Sua conta está sem perfil definido. Procure a coordenação do curso.'],
}

export default function LoginPage() {
  const { loginWithGoogle } = useAuth()
  const navigate = useNavigate()
  const [role, setRole] = useState('student')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState(null) // status devolvido pelo servidor
  const [loading, setLoading] = useState(false)
  const buttonRef = useRef(null)
  const roleRef = useRef(role) // o callback do Google é criado uma vez; lê o papel atual daqui
  roleRef.current = role

  // Começa a acordar o backend assim que a tela abre, antes do usuário clicar em entrar.
  useEffect(() => { wakeServer() }, [])

  useEffect(() => {
    if (!CLIENT_ID) {
      setError('Login com Google não configurado (VITE_GOOGLE_CLIENT_ID).')
      return
    }

    async function onCredential({ credential }) {
      setError('')
      setNotice(null)
      setLoading(true)
      try {
        const data = await loginWithGoogle(credential, roleRef.current)
        if (data.access_token) navigate('/')
        // Ativa mas sem token = papel desconhecido no cadastro: não entra, mas avisa
        else setNotice(data.status === 'active' ? 'norole' : data.status)
      } catch (err) {
        setError(
          isServerWakingUp(err)
            ? 'O servidor estava inativo e ainda está iniciando. Aguarde alguns segundos e tente novamente.'
            : err.response?.data?.detail || 'Não foi possível entrar com o Google. Tente novamente.'
        )
      } finally {
        setLoading(false)
      }
    }

    // O script do Google carrega async: espera ficar disponível.
    let timer
    function init() {
      if (!window.google?.accounts?.id) {
        timer = setTimeout(init, 150)
        return
      }
      window.google.accounts.id.initialize({ client_id: CLIENT_ID, callback: onCredential })
      window.google.accounts.id.renderButton(buttonRef.current, {
        theme: 'outline', size: 'large', text: 'signin_with', locale: 'pt-BR', width: 280,
      })
    }
    init()
    return () => clearTimeout(timer)
  }, [loginWithGoogle, navigate])

  const [noticeClass, noticeText] = STATUS_MESSAGES[notice] || []

  return (
    <div className="login-page">
      <div className="login-card">
        <div style={{ marginBottom: 28 }}>
          <div style={{ fontFamily: "'DM Sans',sans-serif", fontSize: 22, fontWeight: 700, color: 'var(--navy)', marginBottom: 4 }}>
            Ausculta
          </div>
          <p className="login-sub">Entre com sua conta Google para continuar</p>
        </div>

        {error && <div className="alert alert-error">{error}</div>}
        {notice && <div className={`alert ${noticeClass}`}>{noticeText}</div>}

        <div className="form-group">
          <label className="form-label">Perfil (primeiro acesso)</label>
          <select className="form-control" value={role} onChange={e => setRole(e.target.value)}>
            {REQUESTABLE.map(r => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
          </select>
          <div style={{ fontSize: 12, color: '#64748b', marginTop: 6 }}>
            Só vale na primeira vez: a conta fica pendente até alguém autorizado aprovar.
          </div>
        </div>

        <div ref={buttonRef} style={{ display: 'flex', justifyContent: 'center', marginTop: 8, opacity: loading ? 0.5 : 1 }} />
      </div>
    </div>
  )
}
