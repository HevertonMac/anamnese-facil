import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import client from '../api/client'
import { Link } from 'react-router-dom'
import { fmtDue, STATE_BADGE, STATE_LABEL } from './StudentTasks'
const EMPTY = { title: '', instructions: '', due: '', mode: 'random', patientIds: [], picks: {} }

const label = (p) => `Caso ${p.case_number} — ${p.nome}, ${p.idade} anos`
const detail = (err, fallback) => {
  const d = err.response?.data?.detail
  return typeof d === 'string' ? d : fallback
}

// startCreating abre o formulário de nova tarefa; focusTask abre o acompanhamento de uma tarefa (links do Início).
export default function ClassTasks({ classId, startCreating = false, focusTask = null }) {
  const [tasks, setTasks] = useState([])
  const [students, setStudents] = useState([]) // alunos aprovados na turma
  const [patients, setPatients] = useState([])
  const [form, setForm] = useState(EMPTY)
  const [creating, setCreating] = useState(startCreating)
  const [search, setSearch] = useState('')
  const [expanded, setExpanded] = useState(focusTask)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [t, e, p] = await Promise.all([
        client.get(`/classes/${classId}/tasks`),
        client.get(`/classes/${classId}/enrollments`),
        client.get('/kb/patients'),
      ])
      setTasks(t.data)
      setStudents(e.data.filter(x => x.status === 'approved'))
      setPatients(p.data?.patients || p.data || [])
      setError('')
    } catch (err) {
      setError(detail(err, 'Erro ao carregar as tarefas.'))
    }
  }, [classId])

  useEffect(() => { load() }, [load])

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase()
    return q ? patients.filter(p => `${p.case_number} ${p.nome} ${p.queixa_principal}`.toLowerCase().includes(q)) : patients
  }, [patients, search])

  const picked = Object.values(form.picks).filter(Boolean).length
  const valid = form.title.trim() && (form.mode === 'random' ? form.patientIds.length > 0 : picked > 0)

  const togglePatient = (id) => setForm(f => ({
    ...f, patientIds: f.patientIds.includes(id) ? f.patientIds.filter(x => x !== id) : [...f.patientIds, id],
  }))
  const setPick = (studentId, patientId) => setForm(f => ({ ...f, picks: { ...f.picks, [studentId]: patientId } }))
  const pickAll = (patientId) => setForm(f => ({ ...f, picks: Object.fromEntries(students.map(s => [s.student_id, patientId])) }))

  async function act(key, fn) {
    setBusy(key)
    try {
      await fn()
      await load()
    } catch (err) {
      setError(detail(err, 'Não foi possível concluir a ação.'))
    } finally {
      setBusy(null)
    }
  }

  async function create(e) {
    e.preventDefault()
    const body = {
      title: form.title.trim(),
      instructions: form.instructions.trim() || null,
      due_at: form.due ? new Date(form.due).toISOString() : null,
      mode: form.mode,
    }
    if (form.mode === 'random') body.patient_ids = form.patientIds
    else body.assignments = Object.entries(form.picks).filter(([, pid]) => pid).map(([student_id, patient_id]) => ({ student_id, patient_id }))
    await act('new', async () => {
      await client.post(`/classes/${classId}/tasks`, body)
      setForm(EMPTY)
      setCreating(false)
    })
  }

  const toggleStatus = (t) => act(t.id, () => client.patch(`/tasks/${t.id}`, { status: t.status === 'open' ? 'closed' : 'open' }))
  const remove = (t) => {
    if (!window.confirm(`Excluir a tarefa "${t.title}"? As atribuições somem; as conversas já feitas são mantidas.`)) return
    return act(t.id, () => client.delete(`/tasks/${t.id}`))
  }
  const assign = (t, studentId, patientId) => act(`${t.id}-${studentId}`, () =>
    client.put(`/tasks/${t.id}/assignments`, { student_id: studentId, patient_id: patientId }))

  return (
    <div>
      {error && <div className="alert alert-error">{error}</div>}

      {!creating ? (
        <button className="btn btn-primary mb-16" onClick={() => setCreating(true)}>Nova tarefa</button>
      ) : (
        <form onSubmit={create} className="task-card" style={{ background: 'var(--tint)' }}>
          <strong>Nova tarefa</strong>
          <div className="turma-grid" style={{ gridTemplateColumns: '1fr 220px', marginTop: 10 }}>
            <div className="form-group">
              <label className="form-label" htmlFor="tk-title">Título</label>
              <input id="tk-title" className="form-control" value={form.title} maxLength={160} required
                placeholder="Ex.: Anamnese do caso 1" onChange={e => setForm({ ...form, title: e.target.value })} />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="tk-due">Prazo (opcional)</label>
              <input id="tk-due" type="datetime-local" className="form-control" value={form.due}
                onChange={e => setForm({ ...form, due: e.target.value })} />
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="tk-ins">Instruções (opcional)</label>
            <textarea id="tk-ins" className="form-control" rows={2} value={form.instructions} maxLength={4000}
              onChange={e => setForm({ ...form, instructions: e.target.value })} />
          </div>

          <div className="chip-list mb-16" role="group" aria-label="Como atribuir">
            <button type="button" className={`chip${form.mode === 'random' ? ' chip-on' : ''}`} aria-pressed={form.mode === 'random'}
              onClick={() => setForm({ ...form, mode: 'random' })}>Sortear para todos os alunos</button>
            <button type="button" className={`chip${form.mode === 'manual' ? ' chip-on' : ''}`} aria-pressed={form.mode === 'manual'}
              onClick={() => setForm({ ...form, mode: 'manual' })}>Escolher o paciente de cada aluno</button>
          </div>

          {form.mode === 'random' ? (
            <div className="form-group">
              <span className="form-label">Pacientes do sorteio ({form.patientIds.length} escolhidos · {students.length} alunos)</span>
              <input className="form-control mb-8" placeholder="Buscar por caso, nome ou queixa" value={search} onChange={e => setSearch(e.target.value)} />
              <div className="patient-pick">
                {shown.length === 0 && <span className="text-muted">Nenhum paciente encontrado.</span>}
                {shown.map(p => (
                  <label className="patient-row" key={p.id}>
                    <input type="checkbox" checked={form.patientIds.includes(p.id)} onChange={() => togglePatient(p.id)} />
                    <span>{label(p)}<span className="text-muted"> · {p.queixa_principal?.slice(0, 50)}</span></span>
                  </label>
                ))}
              </div>
              <p className="text-muted" style={{ fontSize: 12, margin: '6px 0 0' }}>
                Cada aluno recebe um paciente do conjunto, distribuídos por igual. Escolha só um para todos terem o mesmo caso.
                Quem entrar na turma depois também recebe um sorteado.
              </p>
            </div>
          ) : (
            <div className="form-group">
              <span className="form-label">Paciente de cada aluno</span>
              {students.length === 0 && <span className="text-muted">Nenhum aluno aprovado na turma ainda.</span>}
              {students.length > 0 && (
                <>
                  <div className="assign-row">
                    <span className="text-muted">Aplicar a todos</span>
                    <select className="form-control" value="" onChange={e => e.target.value && pickAll(e.target.value)}>
                      <option value="">Escolher paciente…</option>
                      {patients.map(p => <option key={p.id} value={p.id}>{label(p)}</option>)}
                    </select>
                  </div>
                  {students.map(s => (
                    <div className="assign-row" key={s.student_id}>
                      <span>{s.student_name}</span>
                      <select className="form-control" value={form.picks[s.student_id] || ''} onChange={e => setPick(s.student_id, e.target.value)}>
                        <option value="">— sem tarefa —</option>
                        {patients.map(p => <option key={p.id} value={p.id}>{label(p)}</option>)}
                      </select>
                    </div>
                  ))}
                </>
              )}
            </div>
          )}

          <div className="flex-row" style={{ justifyContent: 'flex-end' }}>
            <button type="button" className="btn btn-outline" onClick={() => { setCreating(false); setForm(EMPTY) }}>Cancelar</button>
            <button className="btn btn-primary" disabled={!valid || busy === 'new'}>{busy === 'new' ? 'Criando…' : 'Criar tarefa'}</button>
          </div>
        </form>
      )}

      {tasks.length === 0 && <p className="text-muted">Nenhuma tarefa nesta turma.</p>}
      {tasks.map(t => {
        const total = t.assignments.length
        const semTarefa = students.filter(s => !t.assignments.some(a => a.student_id === s.student_id))
        return (
          <div className="task-card" key={t.id}>
            <div className="task-head">
              <div>
                <strong>{t.title}</strong>{' '}
                <span className={`badge ${t.status === 'open' ? 'badge-green' : 'badge-gray'}`}>{t.status === 'open' ? 'Aberta' : 'Encerrada'}</span>{' '}
                {t.overdue && t.status === 'open' && <span className="badge badge-red">Prazo vencido</span>}
                <div className="task-meta">
                  {t.mode === 'random' ? `Sorteio entre ${t.pool.length} paciente(s)` : 'Atribuição individual'}
                  {' · '}{t.due_at ? `prazo ${fmtDue(t.due_at)}` : 'sem prazo'}
                  {' · '}{t.done_count}/{total} submetidas
                </div>
              </div>
              <div className="flex-row">
                <button className="btn btn-outline" onClick={() => setExpanded(expanded === t.id ? null : t.id)}>
                  {expanded === t.id ? 'Ocultar' : 'Acompanhar'}
                </button>
                <button className="btn btn-outline" disabled={busy === t.id} onClick={() => toggleStatus(t)}>{t.status === 'open' ? 'Encerrar' : 'Reabrir'}</button>
                <button className="btn btn-danger" disabled={busy === t.id} onClick={() => remove(t)}>Excluir</button>
              </div>
            </div>
            <div className="progress" aria-hidden="true"><span style={{ width: total ? `${(t.done_count / total) * 100}%` : 0 }} /></div>
            {t.instructions && expanded === t.id && <p style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>{t.instructions}</p>}
            {expanded === t.id && (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table>
                  <thead><tr><th>Aluno</th><th>Paciente</th><th>Conversas</th><th>Situação</th><th>Submissão</th></tr></thead>
                  <tbody>
                    {total === 0 && <tr><td colSpan={5}>Nenhum aluno atribuído.</td></tr>}
                    {t.assignments.map(a => (
                      <tr key={a.id}>
                        <td>{a.student_name}</td>
                        <td>{label(a.patient)}</td>
                        <td>{a.sessions}</td>
                        <td><span className={`badge ${STATE_BADGE[a.state]}`}>{STATE_LABEL[a.state]}</span></td>
                        <td>
                          {a.submitted_at ? <>{fmtDue(a.submitted_at)}{' '}</> : '—'}
                          {(a.submitted_at || a.sessions > 0) && <Link to={`/tarefas/${a.id}/revisao`}>{a.submitted_at ? 'Ler' : 'Ver conversa'}</Link>}
                        </td>
                      </tr>
                    ))}
                    {semTarefa.map(s => (
                      <Fragment key={s.student_id}>
                        <tr>
                          <td>{s.student_name}</td>
                          <td colSpan={4}>
                            <select className="form-control" value="" disabled={busy === `${t.id}-${s.student_id}`}
                              onChange={e => e.target.value && assign(t, s.student_id, e.target.value)}>
                              <option value="">Sem paciente — atribuir…</option>
                              {patients.map(p => <option key={p.id} value={p.id}>{label(p)}</option>)}
                            </select>
                          </td>
                        </tr>
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
