import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'
import ClassTasks from '../components/ClassTasks'

const ENROLL_BADGE = { pending: 'badge-amber', approved: 'badge-green', rejected: 'badge-red' }
const ENROLL_LABEL = { pending: 'Pendente', approved: 'Aprovado', rejected: 'Recusado' }
const EMPTY = { period: '', name: '', teacher_ids: [] }

export default function TurmasPage() {
  const [classes, setClasses] = useState([])
  const [teachers, setTeachers] = useState([])
  const [form, setForm] = useState(EMPTY)
  const [open, setOpen] = useState(null) // turma com o painel aberto
  const [panel, setPanel] = useState('alunos') // alunos | tarefas
  const [enrollments, setEnrollments] = useState([])
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')
  const [params, setParams] = useSearchParams()
  const [chooseClass, setChooseClass] = useState(params.get('nova_tarefa') === '1') // vindo do Início
  const [focus, setFocus] = useState({ task: params.get('tarefa'), create: false })
  const applied = useRef(false)
  const [editing, setEditing] = useState(null) // { id, name, period, teacher_ids }
  const [deleting, setDeleting] = useState(null) // turma em confirmação de exclusão
  const [confirmText, setConfirmText] = useState('')

  const load = useCallback(async () => {
    try {
      const [c, t] = await Promise.all([client.get('/classes'), client.get('/classes/teachers')])
      setClasses(c.data)
      setTeachers(t.data)
      setError('')
    } catch (err) {
      setError(err.response?.data?.detail || 'Erro ao carregar turmas.')
    }
  }, [])

  const loadEnrollments = useCallback(async (id) => {
    const { data } = await client.get(`/classes/${id}/enrollments`)
    setEnrollments(data)
  }, [])

  useEffect(() => { load() }, [load])

  async function act(id, fn) {
    setBusy(id)
    try {
      await fn()
      await load()
      if (open && panel === 'alunos') await loadEnrollments(open)
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível concluir a ação.')
    } finally {
      setBusy(null)
    }
  }

  async function create(e) {
    e.preventDefault()
    await act('new', async () => {
      await client.post('/classes', form)
      setForm(EMPTY)
    })
  }

  async function openPanel(c, which) {
    if (open === c.id && panel === which) { setOpen(null); return }
    try {
      if (which === 'alunos') await loadEnrollments(c.id)
      setPanel(which)
      setOpen(c.id)
    } catch (err) {
      setError(err.response?.data?.detail || 'Erro ao carregar alunos.')
    }
  }

  // Links do Início (?turma=&painel=&tarefa=) abrem a turma e o painel certos uma única vez.
  useEffect(() => {
    const id = params.get('turma')
    if (applied.current || !id || classes.length === 0) return
    applied.current = true
    const c = classes.find(x => x.id === id)
    if (c) openPanel(c, params.get('painel') === 'tarefas' ? 'tarefas' : 'alunos')
    setParams({}, { replace: true })
  }, [classes]) // eslint-disable-line react-hooks/exhaustive-deps

  function pickClassForTask(c) {
    setChooseClass(false)
    setParams({}, { replace: true })
    setFocus({ task: null, create: true })
    setPanel('tarefas')
    setOpen(c.id)
  }

  function startEdit(c) {
    setDeleting(null)
    setEditing({ id: c.id, name: c.name, period: c.period || '', teacher_ids: c.teachers.map(t => t.id) })
  }

  async function saveEdit(e) {
    e.preventDefault()
    const { id, ...body } = editing
    await act(id, async () => {
      await client.patch(`/classes/${id}`, body)
      setEditing(null)
    })
  }

  function startDelete(c) {
    setEditing(null)
    setConfirmText('')
    setDeleting(c)
  }

  async function confirmDelete() {
    const c = deleting
    setBusy(c.id)
    try {
      await client.delete(`/classes/${c.id}`)
      setDeleting(null)
      if (open === c.id) setOpen(null)
      await load()
      setError('')
    } catch (err) {
      // 409: já há histórico; a mensagem do servidor orienta a fechar a turma
      setError(err.response?.data?.detail || 'Não foi possível excluir a turma.')
      setDeleting(null)
    } finally {
      setBusy(null)
    }
  }

  const toggleStatus = (c) => act(c.id, () =>
    client.patch(`/classes/${c.id}`, { status: c.status === 'open' ? 'closed' : 'open' }))
  const decide = (en, action) => act(en.id, () => client.post(`/classes/enrollments/${en.id}/${action}`))

  return (
    <Layout title="Turmas">
      {error && <div className="alert alert-error">{error}</div>}

      {chooseClass && (
        <div className="card mb-16">
          <h2 className="turma-form-title">Para qual turma é a nova tarefa?</h2>
          {classes.filter(c => c.status === 'open').length === 0 ? (
            <p className="text-muted" style={{ marginBottom: 0 }}>Não há turma aberta. Crie uma turma abaixo para poder criar tarefas.</p>
          ) : (
            <div className="chip-list" role="group" aria-label="Turmas">
              {classes.filter(c => c.status === 'open').map(c => (
                <button type="button" key={c.id} className="chip" onClick={() => pickClassForTask(c)}>{c.title}</button>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="card mb-16">
        <form onSubmit={create} className="turma-form">
          <div>
            <h2 className="turma-form-title">Nova turma</h2>
            <p className="text-muted turma-form-sub">A turma é o período mais o nome da disciplina.</p>
          </div>

          <div className="turma-grid">
            <div className="form-group">
              <label className="form-label" htmlFor="turma-periodo">Período</label>
              <input id="turma-periodo" className="form-control" placeholder="2026.3"
                value={form.period} onChange={e => setForm({ ...form, period: e.target.value })} required maxLength={30} />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="turma-nome">Disciplina</label>
              <input id="turma-nome" className="form-control" placeholder="Anamnese em cavalos"
                value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} required maxLength={160} />
            </div>
          </div>

          <div className="form-group">
            <span className="form-label">Professores responsáveis</span>
            <div className="chip-list" role="group" aria-label="Professores responsáveis">
              {teachers.length === 0 && <span className="text-muted">Nenhum professor disponível.</span>}
              {teachers.map(t => {
                const on = form.teacher_ids.includes(t.id)
                return (
                  <button type="button" key={t.id} className={`chip${on ? ' chip-on' : ''}`} aria-pressed={on}
                    onClick={() => setForm({
                      ...form,
                      teacher_ids: on ? form.teacher_ids.filter(id => id !== t.id) : [...form.teacher_ids, t.id],
                    })}>
                    {on ? '✓ ' : ''}{t.full_name}
                  </button>
                )
              })}
            </div>
            <p className="text-muted turma-form-hint">Toque para marcar ou desmarcar. Se você é professor, já entra como responsável.</p>
          </div>

          <div className="turma-form-footer">
            <span className="turma-preview">
              {form.period.trim() || form.name.trim()
                ? <>Prévia: <strong>{[form.period.trim(), form.name.trim()].filter(Boolean).join(' - ')}</strong></>
                : <span className="text-muted">Preencha o período e a disciplina.</span>}
            </span>
            <button className="btn btn-primary" disabled={busy === 'new' || !form.period.trim() || !form.name.trim()}>
              {busy === 'new' ? 'Criando...' : 'Criar turma'}
            </button>
          </div>
        </form>
      </div>

      {editing && (
        <div className="card mb-16">
          <form onSubmit={saveEdit} className="turma-form">
            <h2 className="turma-form-title">Editar turma</h2>
            <div className="turma-grid">
              <div className="form-group">
                <label className="form-label" htmlFor="edit-periodo">Período</label>
                <input id="edit-periodo" className="form-control" value={editing.period} required maxLength={30}
                  onChange={e => setEditing({ ...editing, period: e.target.value })} />
              </div>
              <div className="form-group">
                <label className="form-label" htmlFor="edit-nome">Disciplina</label>
                <input id="edit-nome" className="form-control" value={editing.name} required maxLength={160}
                  onChange={e => setEditing({ ...editing, name: e.target.value })} />
              </div>
            </div>
            <div className="form-group">
              <span className="form-label">Professores responsáveis</span>
              <div className="chip-list" role="group" aria-label="Professores responsáveis">
                {teachers.map(t => {
                  const on = editing.teacher_ids.includes(t.id)
                  return (
                    <button type="button" key={t.id} className={`chip${on ? ' chip-on' : ''}`} aria-pressed={on}
                      onClick={() => setEditing({
                        ...editing,
                        teacher_ids: on ? editing.teacher_ids.filter(id => id !== t.id) : [...editing.teacher_ids, t.id],
                      })}>
                      {on ? '✓ ' : ''}{t.full_name}
                    </button>
                  )
                })}
              </div>
            </div>
            <div className="turma-form-footer">
              <button type="button" className="btn btn-outline" onClick={() => setEditing(null)}>Cancelar</button>
              <button className="btn btn-primary" disabled={busy === editing.id || !editing.period.trim() || !editing.name.trim()}>
                {busy === editing.id ? 'Salvando...' : 'Salvar alterações'}
              </button>
            </div>
          </form>
        </div>
      )}

      {deleting && (
        <div className="card mb-16" role="alertdialog" aria-label="Confirmar exclusão da turma">
          <h2 className="turma-form-title">Excluir "{deleting.title}"?</h2>
          <p className="text-muted">
            A turma, suas tarefas e matrículas serão apagadas e isso não pode ser desfeito. Se já houver conversas
            ou submissões de alunos, a exclusão é recusada para preservar o histórico; nesse caso, use "Fechar".
            Digite o nome da disciplina para confirmar.
          </p>
          <input className="form-control" aria-label="Nome da disciplina" placeholder={deleting.name}
            value={confirmText} onChange={e => setConfirmText(e.target.value)} />
          <div className="turma-form-footer" style={{ marginTop: 12 }}>
            <button className="btn btn-outline" onClick={() => setDeleting(null)}>Cancelar</button>
            <button className="btn btn-danger" disabled={busy === deleting.id || confirmText.trim() !== deleting.name}
              onClick={confirmDelete}>Excluir turma</button>
          </div>
        </div>
      )}

      <div className="card">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Turma</th><th>Professores</th><th>Alunos</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {classes.length === 0 && <tr><td colSpan={5}>Nenhuma turma.</td></tr>}
              {classes.map(c => (
                <Fragment key={c.id}>
                  <tr>
                    <td><Link to={`/turmas/${c.id}`}>{c.title}</Link></td>
                    <td>{c.teachers.map(t => t.full_name).join(', ') || '—'}</td>
                    <td>{c.approved_count} aprovados{c.pending_count > 0 && ` · ${c.pending_count} pendentes`}</td>
                    <td><span className={`badge ${c.status === 'open' ? 'badge-green' : 'badge-gray'}`}>{c.status === 'open' ? 'Aberta' : 'Fechada'}</span></td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <button className="btn btn-outline" onClick={() => openPanel(c, 'alunos')}>{open === c.id && panel === 'alunos' ? 'Ocultar alunos' : 'Alunos'}</button>{' '}
                      <button className="btn btn-outline" onClick={() => openPanel(c, 'tarefas')}>{open === c.id && panel === 'tarefas' ? 'Ocultar tarefas' : 'Tarefas'}</button>{' '}
                      <button className="btn btn-outline" disabled={busy === c.id} onClick={() => toggleStatus(c)}>
                        {c.status === 'open' ? 'Fechar' : 'Reabrir'}
                      </button>{' '}
                      <button className="btn btn-outline" onClick={() => startEdit(c)}>Editar</button>{' '}
                      <button className="btn btn-danger" onClick={() => startDelete(c)}>Excluir</button>
                    </td>
                  </tr>
                  {open === c.id && (
                    <tr>
                      <td colSpan={5}>
                        {panel === 'tarefas' ? <ClassTasks key={`${c.id}-${focus.create}-${focus.task}`} classId={c.id} startCreating={focus.create} focusTask={focus.task} /> : enrollments.length === 0 ? 'Nenhum pedido de matrícula.' : enrollments.map(en => (
                          <div key={en.id} className="flex-row" style={{ gap: 12, padding: '6px 0' }}>
                            <span style={{ flex: 1 }}>{en.student_name} · {en.student_email}</span>
                            <span className={`badge ${ENROLL_BADGE[en.status]}`}>{ENROLL_LABEL[en.status]}</span>
                            {en.status !== 'approved' && <button className="btn btn-primary" disabled={busy === en.id} onClick={() => decide(en, 'approve')}>Aprovar</button>}
                            {en.status !== 'rejected' && <button className="btn btn-danger" disabled={busy === en.id} onClick={() => decide(en, 'reject')}>Recusar</button>}
                          </div>
                        ))}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Layout>
  )
}
