import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import client from '../api/client'

// "Concluída" = anamnese submetida.
export const STATE_BADGE = { pending: 'badge-gray', in_progress: 'badge-amber', to_submit: 'badge-amber', done: 'badge-green' }
export const STATE_LABEL = { pending: 'Não iniciada', in_progress: 'Em andamento', to_submit: 'Falta submeter', done: 'Concluída' }

export const fmtDue = (iso) => new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })

// Aluno só conversa com os pacientes que as tarefas atribuíram a ele.
// `preloaded`/`onChange`: a página da turma já trouxe as tarefas e recarrega por conta própria.
export default function StudentTasks({ preloaded = null, onChange = null, hideIntro = false }) {
  const navigate = useNavigate()
  const [loaded, setTasks] = useState(null)
  const tasks = preloaded ?? loaded
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const { data } = await client.get('/tasks/mine')
      setTasks(data)
    } catch {
      setError('Não foi possível carregar suas tarefas.')
      setTasks([])
    }
  }, [])

  useEffect(() => { if (!preloaded) load() }, [load, preloaded])

  async function start(t) {
    setBusy(t.id)
    setError('')
    try {
      const { data } = await client.post('/chat/sessions', { assignment_id: t.id })
      navigate(`/chat/${data.id}`)
    } catch (err) {
      const d = err.response?.data?.detail
      setError(typeof d === 'string' ? d : 'Não foi possível iniciar a conversa.')
      setBusy(null)
      if (onChange) onChange(); else load()
    }
  }

  if (tasks === null) return <div className="text-muted">Carregando…</div>

  return (
    <div style={{ maxWidth: 760 }}>
      {!hideIntro && <p style={{ marginTop: 0 }}>
        Você conversa com os pacientes virtuais que seus professores atribuíram em cada tarefa.
        O paciente só responde ao que for perguntado.
      </p>}
      {error && <div className="alert alert-error">{error}</div>}
      {tasks.length === 0 && !error && (
        <div className="card">Você ainda não tem tarefas. Quando um professor atribuir um paciente, ele aparece aqui.</div>
      )}
      {tasks.map(t => (
        <div className="card mb-16" key={t.id}>
          <div className="flex-row" style={{ justifyContent: 'space-between' }}>
            <div>
              <strong>{t.task_title}</strong>
              <div className="text-muted" style={{ fontSize: 12.5 }}>{t.class_title}</div>
            </div>
            <div className="flex-row" style={{ gap: 6 }}>
              {t.overdue && <span className="badge badge-red">Atrasada</span>}
              <span className={`badge ${STATE_BADGE[t.state]}`}>{STATE_LABEL[t.state]}</span>
            </div>
          </div>
          {t.instructions && <p style={{ whiteSpace: 'pre-wrap', margin: '10px 0 0' }}>{t.instructions}</p>}
          <div className="task-patient">
            <div>
              <div className="form-label" style={{ marginBottom: 2 }}>Seu paciente</div>
              <strong>Caso {t.patient.case_number} — {t.patient.nome}, {t.patient.idade} anos</strong>
              <div className="text-muted" style={{ fontSize: 13 }}>{t.patient.queixa_principal?.slice(0, 120)}</div>
            </div>
          </div>
          <div className="flex-row" style={{ marginTop: 12, justifyContent: 'space-between' }}>
            <span className="text-muted" style={{ fontSize: 12.5 }}>
              {t.due_at ? `Prazo: ${fmtDue(t.due_at)}` : 'Sem prazo'}{t.submitted_at && ` · submetida em ${fmtDue(t.submitted_at)}`}
            </span>
            <div className="flex-row">
              {t.last_session_id && (
                <button className="btn btn-outline" onClick={() => navigate(`/chat/${t.last_session_id}`)}>Ver última conversa</button>
              )}
              {(t.has_interview || t.submitted_at) && (
                <button className={`btn ${t.state === 'done' ? 'btn-outline' : 'btn-primary'}`} onClick={() => navigate(`/tarefas/${t.id}`)}>
                  {t.submitted_at ? (t.can_write ? 'Ver/editar anamnese' : 'Ver anamnese') : 'Redigir anamnese'}
                </button>
              )}
              <button className="btn btn-primary" disabled={!t.can_start || busy === t.id} onClick={() => start(t)}>
                {!t.can_start ? 'Tarefa encerrada' : busy === t.id ? 'Iniciando…' : t.last_session_id ? 'Nova conversa' : 'Iniciar conversa'}
              </button>
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}
