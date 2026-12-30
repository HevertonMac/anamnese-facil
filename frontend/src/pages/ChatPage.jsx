import { useState, useEffect, useRef } from 'react'
import useLocalDraft from '../hooks/useLocalDraft'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'
import useChatConfig from '../hooks/useChatConfig'
import StudentTasks from '../components/StudentTasks'
import { useAuth } from '../contexts/AuthContext'

function errorMessage(err, fallback) {
  const d = err.response?.data?.detail
  return typeof d === 'string' ? d : fallback
}

function PatientPicker() {
  const navigate = useNavigate()
  const config = useChatConfig()
  const [patients, setPatients] = useState([])
  const [searchParams] = useSearchParams()
  const [patientId, setPatientId] = useState(searchParams.get('paciente') || '')
  const [model, setModel] = useState('')
  const [loading, setLoading] = useState(true)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    client.get('/kb/patients')
      .then(r => setPatients(r.data?.patients || r.data || []))
      .catch(() => setError('Não foi possível carregar os pacientes.'))
      .finally(() => setLoading(false))
  }, [])

  async function start(e) {
    e.preventDefault()
    setStarting(true)
    setError('')
    try {
      const payload = { patient_id: patientId }
      if (config?.can_choose_model && model) payload.model = model
      const r = await client.post('/chat/sessions', payload)
      navigate(`/chat/${r.data.id}`)
    } catch (err) {
      setError(errorMessage(err, 'Não foi possível iniciar a sessão.'))
      setStarting(false)
    }
  }

  return (
    <div className="card" style={{ maxWidth: 560 }}>
      <p style={{ marginTop: 0 }}>
        Escolha um paciente virtual e conduza a anamnese conversando com ele. O paciente só responde ao que for perguntado.
      </p>
      {error && <div className="alert alert-error">{error}</div>}
      <form onSubmit={start}>
        <div className="form-group">
          <label className="form-label">Paciente</label>
          <select className="form-control" value={patientId} onChange={e => setPatientId(e.target.value)} required disabled={loading}>
            <option value="">{loading ? 'Carregando…' : 'Selecione…'}</option>
            {patients.map(p => (
              <option key={p.id} value={p.id}>
                Caso {p.case_number} — {p.nome}, {p.idade} anos ({p.queixa_principal?.slice(0, 40)})
              </option>
            ))}
          </select>
        </div>
        {config?.can_choose_model && (
          <div className="form-group">
            <label className="form-label">Modelo de IA (OpenAI)</label>
            <select className="form-control" value={model || config.default_model} onChange={e => setModel(e.target.value)}>
              {config.models.map(m => (
                <option key={m.id} value={m.id}>{m.id}</option>
              ))}
            </select>
          </div>
        )}
        <button className="btn btn-primary" disabled={!patientId || starting}>
          {starting ? 'Iniciando…' : 'Iniciar conversa'}
        </button>
      </form>
    </div>
  )
}

function CaseContext({ patient, session }) {
  if (!patient) return null
  const cd = patient.case_data || {}
  const sexo = patient.sexo === 'M' ? 'Masculino' : patient.sexo === 'F' ? 'Feminino' : patient.sexo
  const resumo = [patient.nome, patient.idade ? `${patient.idade} anos` : null, sexo].filter(Boolean).join(' · ')
  return (
    <details open className="chat-context" style={{ marginBottom: 12 }}>
      <summary style={{ cursor: 'pointer', fontWeight: 600 }}>Contexto do caso</summary>
      <div style={{ marginTop: 8, fontSize: 14, lineHeight: 1.5 }}>
        <div style={{ fontWeight: 600 }}>{resumo}</div>
        {session?.acompanhante_label && (
          <div className="text-muted" style={{ marginTop: 2 }}>
            Na consulta: {patient.nome?.split(' ')[0] || 'Paciente'} (paciente) e {session.acompanhante_label} ·{' '}
            {session.acompanhante_presente ? 'presente na sala' : 'saiu da sala'}
          </div>
        )}
        {cd.contexto_aluno
          ? <p style={{ margin: '6px 0 0', whiteSpace: 'pre-wrap' }}>{cd.contexto_aluno}</p>
          : <p className="text-muted" style={{ margin: '6px 0 0' }}>Este caso não tem contexto cadastrado.</p>}
      </div>
    </details>
  )
}

function ChatSession({ sessionId }) {
  const { user } = useAuth()
  const [session, setSession] = useState(null)
  const [patient, setPatient] = useState(null)
  const [messages, setMessages] = useState([])
  const [input, setInput, clearInput] = useLocalDraft(`chat:${sessionId}`)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const bottomRef = useRef(null)

  useEffect(() => {
    client.get(`/chat/sessions/${sessionId}`)
      .then(r => { setSession(r.data); setMessages(r.data.messages || []) })
      .catch(err => setError(errorMessage(err, 'Sessão não encontrada.')))
  }, [sessionId])

  useEffect(() => {
    if (!session?.patient_id) return
    client.get(`/kb/patients/${session.patient_id}`)
      .then(r => setPatient(r.data))
      .catch(() => {}) // o contexto é complementar: a conversa funciona sem ele
  }, [session?.patient_id])

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, sending])

  // Conversa de outro usuário (docente lendo a de um aluno) abre só para leitura.
  const readOnly = !!session && session.student_id !== user?.id
  const active = session?.status === 'active' && !readOnly

  async function send(e) {
    e.preventDefault()
    const content = input.trim()
    if (!content || sending) return
    setSending(true)
    setError('')
    try {
      const r = await client.post(`/chat/sessions/${sessionId}/messages`, { content })
      setMessages(ms => [...ms, r.data.user_message, r.data.patient_message])
      clearInput()
    } catch (err) {
      setError(errorMessage(err, 'Falha ao enviar a mensagem. Tente novamente.'))
    } finally {
      setSending(false)
    }
  }

  async function toggleAcompanhante() {
    setError('')
    try {
      const r = await client.post(`/chat/sessions/${sessionId}/acompanhante`, { presente: !session.acompanhante_presente })
      setSession(s => ({ ...s, ...r.data, messages: undefined }))
      const hist = await client.get(`/chat/sessions/${sessionId}`)
      setMessages(hist.data.messages || [])
    } catch (err) {
      setError(errorMessage(err, 'Não foi possível alterar a presença do acompanhante.'))
    }
  }

  async function end() {
    try {
      const r = await client.post(`/chat/sessions/${sessionId}/end`)
      setSession(r.data)
    } catch (err) {
      setError(errorMessage(err, 'Não foi possível encerrar a sessão.'))
    }
  }

  return (
    <div className="card chat-box">
      <div className="chat-header">
        <span className={`badge ${session?.status === 'active' ? 'badge-green' : 'badge-gray'}`}>{session?.status === 'active' ? 'Em andamento' : 'Encerrada'}</span>
        {readOnly && <span className="badge badge-blue">Somente leitura</span>}
        {/* Aluno só vê o caso completo depois de submeter a anamnese; antes, redige sem gabarito. */}
        {session?.assignment_id && !readOnly && (
          <Link className="btn btn-primary" to={`/tarefas/${session.assignment_id}`}>Redigir anamnese</Link>
        )}
        {!active && session && !readOnly && !session.assignment_id && (
          <Link className="btn btn-outline" to={`/pacientes/${session.patient_id}`}>Ver gabarito do caso</Link>
        )}
        {active && session.acompanhante_label && (
          <button className="btn btn-outline" style={{ marginLeft: 'auto' }} onClick={toggleAcompanhante}>
            {session.acompanhante_presente ? `Pedir que ${session.acompanhante_label} saia da sala` : 'Chamar de volta'}
          </button>
        )}
        {active && <button className="btn btn-outline" style={session.acompanhante_label ? { marginLeft: 0 } : undefined} onClick={end}>Encerrar sessão</button>}
      </div>

      <CaseContext patient={patient} session={session} />

      <div className="chat-messages">
        {messages.length === 0 && !error && (
          <div className="chat-empty">{readOnly ? 'Esta conversa ainda não tem mensagens.' : 'Cumprimente o paciente para começar a anamnese.'}</div>
        )}
        {messages.map(m => m.role === 'evento' ? (
          <div key={m.id} className="chat-event">{m.content}</div>
        ) : (
          <div key={m.id} className={`chat-row ${m.role === 'user' ? 'chat-row-user' : 'chat-row-patient'}`}>
            <div className={`chat-bubble ${m.role === 'user' ? 'chat-bubble-user' : 'chat-bubble-patient'}`}>
              {m.content}
            </div>
          </div>
        ))}
        {sending && <div className="chat-row chat-row-patient"><div className="chat-bubble chat-bubble-patient">…</div></div>}
        <div ref={bottomRef} />
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {readOnly ? (
        <div className="chat-event">Você está lendo a conversa de um aluno. Não é possível enviar mensagens.</div>
      ) : (
      <form onSubmit={send} className="chat-input">
        <input
          className="form-control"
          value={input}
          onChange={e => setInput(e.target.value)}
          placeholder={active ? 'Digite sua pergunta ao paciente…' : 'Sessão encerrada'}
          disabled={!active || sending}
          maxLength={1000}
        />
        <button className="btn btn-primary" disabled={!active || sending || !input.trim()}>Enviar</button>
      </form>
      )}
    </div>
  )
}

export default function ChatPage() {
  const { sessionId } = useParams()
  const { user } = useAuth()
  const isStudent = user?.role === 'student'
  return (
    <Layout title={isStudent && !sessionId ? 'Minhas tarefas' : 'Chat com paciente virtual'}>
      {sessionId ? <ChatSession key={sessionId} sessionId={sessionId} /> : isStudent ? <StudentTasks /> : <PatientPicker />}
    </Layout>
  )
}
