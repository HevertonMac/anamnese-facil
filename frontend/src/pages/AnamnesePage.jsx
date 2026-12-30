import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'
import { fmtDue } from '../components/StudentTasks'

const detail = (err, fallback) => {
  const d = err.response?.data?.detail
  return typeof d === 'string' ? d : fallback
}
const fmtTime = (d) => new Date(d).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const AUTOSAVE_MS = 1500

// Conversa (somente leitura) das sessões da atribuição.
function Conversation({ sessions }) {
  const [idx, setIdx] = useState(sessions.length - 1)
  useEffect(() => { setIdx(sessions.length - 1) }, [sessions.length])
  const s = sessions[idx]
  if (!s) return <div className="text-muted">Nenhuma conversa ainda.</div>
  return (
    <div>
      {sessions.length > 1 && (
        <select className="form-control mb-8" value={idx} onChange={e => setIdx(Number(e.target.value))} aria-label="Conversa">
          {sessions.map((x, i) => <option key={x.id} value={i}>Conversa {i + 1} · {x.started_at ? fmtTime(x.started_at) : ''}</option>)}
        </select>
      )}
      <div className="chat-messages" style={{ maxHeight: '60vh', overflowY: 'auto' }}>
        {s.messages.length === 0 && <div className="chat-empty">Sem mensagens.</div>}
        {s.messages.map(m => m.role === 'evento' ? (
          <div key={m.id} className="chat-event">{m.content}</div>
        ) : (
          <div key={m.id} className={`chat-row ${m.role === 'user' ? 'chat-row-user' : 'chat-row-patient'}`}>
            <div className={`chat-bubble ${m.role === 'user' ? 'chat-bubble-user' : 'chat-bubble-patient'}`}>{m.content}</div>
          </div>
        ))}
      </div>
    </div>
  )
}

function TaskHeader({ task, patient, extra }) {
  return (
    <div className="card mb-16">
      <div className="flex-row" style={{ justifyContent: 'space-between' }}>
        <div>
          <strong>{task.title}</strong>
          <div className="text-muted" style={{ fontSize: 13 }}>
            Caso {patient.case_number} — {patient.nome}, {patient.idade} anos
            {' · '}{task.due_at ? `prazo ${fmtDue(task.due_at)}` : 'sem prazo'}
          </div>
        </div>
        {extra}
      </div>
      {task.instructions && <p style={{ whiteSpace: 'pre-wrap', margin: '10px 0 0' }}>{task.instructions}</p>}
    </div>
  )
}

// Aluno: consulta a própria conversa e redige a anamnese com as próprias palavras (sem sugestões nem gabarito).
function Writer({ assignmentId }) {
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [fields, setFields] = useState(null)
  const [error, setError] = useState('')
  const [saveState, setSaveState] = useState('') // '' | saving | saved | error
  const [savedAt, setSavedAt] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [startBusy, setStartBusy] = useState(false)
  const dirty = useRef(false)
  const localKey = `ausculta_anamnese:${assignmentId}`

  const load = useCallback(async () => {
    try {
      const { data: d } = await client.get(`/anamnese/assignments/${assignmentId}`)
      // Cópia local mais nova que a do servidor (ex.: a sessão expirou ou a rede caiu antes do salvamento)
      let initial = d.draft
      try {
        const local = JSON.parse(localStorage.getItem(localKey) || 'null')
        if (local && (!d.draft_saved_at || local.ts > new Date(d.draft_saved_at).getTime())) {
          initial = { ...d.draft, ...local.fields }
          dirty.current = true
        }
      } catch { /* cópia local inválida: ignora */ }
      setData(d)
      setFields(initial)
      if (d.draft_saved_at) setSavedAt(d.draft_saved_at)
    } catch (err) {
      setError(detail(err, 'Não foi possível carregar a tarefa.'))
    }
  }, [assignmentId, localKey])

  useEffect(() => { load() }, [load])

  const edit = (key, value) => {
    dirty.current = true
    setFields(f => ({ ...f, [key]: value }))
  }

  // Guarda no navegador a cada alteração e no servidor após uma pausa na digitação.
  useEffect(() => {
    if (!fields || !data?.can_edit || !dirty.current) return
    try { localStorage.setItem(localKey, JSON.stringify({ fields, ts: Date.now() })) } catch { /* cheio */ }
    setSaveState('saving')
    const t = setTimeout(async () => {
      try {
        const { data: r } = await client.put(`/anamnese/assignments/${assignmentId}/draft`, { fields })
        setSavedAt(r.saved_at)
        setSaveState('saved')
        dirty.current = false
        localStorage.removeItem(localKey)
      } catch (err) {
        setSaveState('error')
        if (err.response?.status === 409) setError(detail(err, 'Não é mais possível editar.'))
      }
    }, AUTOSAVE_MS)
    return () => clearTimeout(t)
  }, [fields, data?.can_edit, assignmentId, localKey])

  const changedSinceSubmit = useMemo(() => {
    if (!data?.submitted_content || !fields) return false
    return Object.keys(fields).some(k => (fields[k] || '') !== (data.submitted_content[k] || ''))
  }, [data, fields])

  async function submit() {
    setSubmitting(true)
    setError('')
    try {
      const { data: r } = await client.post(`/anamnese/assignments/${assignmentId}/submit`, { fields })
      dirty.current = false
      localStorage.removeItem(localKey)
      setData(d => ({ ...d, submitted_at: r.submitted_at, submitted_content: { ...fields } }))
      setSaveState('saved')
    } catch (err) {
      setError(detail(err, 'Não foi possível submeter a anamnese.'))
    } finally {
      setSubmitting(false)
    }
  }

  async function openChat() {
    const last = data.sessions[data.sessions.length - 1]
    if (last) { navigate(`/chat/${last.id}`); return }
    setStartBusy(true)
    try {
      const { data: s } = await client.post('/chat/sessions', { assignment_id: assignmentId })
      navigate(`/chat/${s.id}`)
    } catch (err) {
      setError(detail(err, 'Não foi possível iniciar a conversa.'))
      setStartBusy(false)
    }
  }

  if (error && !data) return <Layout title="Anamnese"><div className="alert alert-error">{error}</div></Layout>
  if (!data || !fields) return <Layout title="Anamnese"><div className="text-muted">Carregando…</div></Layout>

  const locked = !data.can_edit
  const canSubmit = data.can_edit && data.has_interview && !submitting
  const statusText = saveState === 'saving' ? 'Salvando…'
    : saveState === 'error' ? 'Não foi possível salvar agora; o texto está guardado neste navegador.'
    : savedAt ? `Rascunho salvo às ${new Date(savedAt).toLocaleTimeString('pt-BR', { timeStyle: 'short' })}` : ''

  return (
    <Layout title="Anamnese">
      <p style={{ marginTop: 0 }}><Link to="/chat">← Minhas tarefas</Link></p>
      <TaskHeader task={data.task} patient={data.patient} extra={
        data.submitted_at
          ? <span className="badge badge-green">Submetida em {fmtTime(data.submitted_at)}</span>
          : <span className="badge badge-amber">Não submetida</span>
      } />
      {error && <div className="alert alert-error">{error}</div>}
      {locked && <div className="alert alert-warn">
        {data.task.status !== 'open' ? 'Esta tarefa está encerrada.' : 'O prazo terminou.'} A anamnese não pode mais ser alterada.
      </div>}
      {data.submitted_at && data.submitted_content && (
        <div className="alert alert-success">
          Anamnese submetida em {fmtTime(data.submitted_at)}.
          {changedSinceSubmit && data.can_edit && ' Você tem alterações ainda não enviadas: use "Reenviar".'}
          {' '}<Link to={`/pacientes/${data.patient.id}`}>Ver o caso completo</Link>
        </div>
      )}

      <div className="anamnese-grid" style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 5fr) minmax(320px, 7fr)', gap: 16, alignItems: 'start' }}>
        <div className="card">
          <div className="flex-row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
            <strong>Sua conversa com o paciente</strong>
            {data.can_edit && <button className="btn btn-outline" disabled={startBusy} onClick={openChat}>
              {data.sessions.length ? 'Abrir o chat' : 'Conversar com o paciente'}
            </button>}
          </div>
          <Conversation sessions={data.sessions} />
        </div>

        <form className="card" onSubmit={e => { e.preventDefault(); submit() }}>
          <strong>Sua anamnese</strong>
          <p className="text-muted" style={{ fontSize: 13, margin: '4px 0 12px' }}>
            Escreva com as suas palavras o que você apurou na conversa.
          </p>
          {data.field_specs.map(f => (
            <div className="form-group" key={f.key}>
              <label className="form-label" htmlFor={`f-${f.key}`}>{f.label}</label>
              <textarea id={`f-${f.key}`} className="form-control" rows={f.key === 'historia_doenca_atual' ? 6 : 3}
                value={fields[f.key] || ''} disabled={locked} maxLength={8000}
                onChange={e => edit(f.key, e.target.value)} />
            </div>
          ))}
          <div className="flex-row" style={{ justifyContent: 'space-between' }}>
            <span className="text-muted" style={{ fontSize: 12.5 }} aria-live="polite">{statusText}</span>
            <button className="btn btn-primary" disabled={!canSubmit}>
              {submitting ? 'Enviando…' : data.submitted_at ? 'Reenviar anamnese' : 'Submeter anamnese'}
            </button>
          </div>
          {!data.has_interview && data.can_edit && (
            <p className="text-muted" style={{ fontSize: 12.5, marginBottom: 0 }}>
              Para submeter, primeiro converse com o paciente.
            </p>
          )}
        </form>
      </div>
    </Layout>
  )
}

// Professor: anamnese submetida ao lado da conversa que a originou.
function Reviewer({ assignmentId }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    client.get(`/anamnese/assignments/${assignmentId}/review`)
      .then(r => setData(r.data))
      .catch(err => setError(detail(err, 'Não foi possível carregar a submissão.')))
  }, [assignmentId])

  if (error) return <Layout title="Anamnese do aluno"><div className="alert alert-error">{error}</div></Layout>
  if (!data) return <Layout title="Anamnese do aluno"><div className="text-muted">Carregando…</div></Layout>
  return (
    <Layout title="Anamnese do aluno">
      <p style={{ marginTop: 0 }}><Link to={`/turmas`}>← Turmas</Link></p>
      <TaskHeader task={data.task} patient={data.patient} extra={
        data.submitted_at
          ? <span className="badge badge-green">Submetida em {fmtTime(data.submitted_at)}</span>
          : <span className="badge badge-gray">Ainda não submetida</span>
      } />
      <div className="alert alert-info">Aluno: <strong>{data.student_name}</strong></div>
      <div className="anamnese-grid" style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 5fr) minmax(320px, 7fr)', gap: 16, alignItems: 'start' }}>
        <div className="card">
          <strong>Conversa</strong>
          <Conversation sessions={data.sessions} />
        </div>
        <div className="card">
          <strong>Anamnese submetida</strong>
          {!data.content && <p className="text-muted">O aluno ainda não submeteu a anamnese.</p>}
          {data.content && data.field_specs.map(f => (
            <div key={f.key} style={{ marginTop: 12 }}>
              <div className="form-label">{f.label}</div>
              <div style={{ whiteSpace: 'pre-wrap' }}>{data.content[f.key] || <span className="text-muted">—</span>}</div>
            </div>
          ))}
        </div>
      </div>
    </Layout>
  )
}

export default function AnamnesePage({ review = false }) {
  const { assignmentId } = useParams()
  return review ? <Reviewer assignmentId={assignmentId} /> : <Writer assignmentId={assignmentId} />
}
