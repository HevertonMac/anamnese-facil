import { useCallback, useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'
import { useAuth } from '../contexts/AuthContext'
import StudentTasks from '../components/StudentTasks'
import ClassTasks from '../components/ClassTasks'

const ENROLL_BADGE = { pending: 'badge-amber', approved: 'badge-green', rejected: 'badge-red' }
const ENROLL_LABEL = { pending: 'Pendente', approved: 'Aprovado', rejected: 'Recusado' }

// Ambiente virtual da turma: o aluno vê a turma e as próprias tarefas; o docente, alunos, matrículas e tarefas.
export default function ClassPage() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const { user } = useAuth()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(null)

  const load = useCallback(async () => {
    try {
      const r = await client.get(`/classes/${id}/overview`)
      setData(r.data)
      setError('')
    } catch (err) {
      setError(err.response?.status === 403
        ? 'Você não tem acesso a esta turma.'
        : err.response?.data?.detail || 'Não foi possível carregar a turma.')
    }
  }, [id])

  useEffect(() => { setData(null); load() }, [load])

  async function decide(en, action) {
    setBusy(en.id)
    try {
      await client.post(`/classes/enrollments/${en.id}/${action}`)
      await load()
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível concluir a ação.')
    } finally {
      setBusy(null)
    }
  }

  const info = data?.info
  const back = user?.role === 'student' ? '/matricula' : '/turmas'

  return (
    <Layout title={info ? info.title : 'Turma'}>
      <p style={{ marginTop: 0 }}><Link to={back}>← Voltar às turmas</Link></p>
      {error && <div className="alert alert-error">{error}</div>}
      {!data && !error && <div className="text-muted">Carregando…</div>}
      {data && (
        <>
          <div className="card mb-16">
            <div className="flex-row" style={{ justifyContent: 'space-between' }}>
              <div>
                <strong>{info.name}</strong>
                <div className="text-muted" style={{ fontSize: 13 }}>
                  {info.period ? `Período ${info.period}` : 'Sem período'} · Professores:{' '}
                  {info.teachers.map(t => t.full_name).join(', ') || '—'}
                </div>
              </div>
              <span className={`badge ${info.status === 'open' ? 'badge-green' : 'badge-gray'}`}>
                {info.status === 'open' ? 'Aberta' : 'Fechada'}
              </span>
            </div>
          </div>

          {data.view === 'student' ? (
            <>
              <h2 className="turma-form-title">Minhas tarefas nesta turma</h2>
              <StudentTasks preloaded={data.my_tasks} onChange={load} hideIntro />
            </>
          ) : (
            <>
              <div className="card mb-16">
                <h2 className="turma-form-title">Alunos e matrículas</h2>
                {data.enrollments.length === 0 && <p className="text-muted">Nenhum pedido de matrícula.</p>}
                {data.enrollments.map(en => (
                  <div key={en.id} className="flex-row" style={{ gap: 12, padding: '6px 0' }}>
                    <span style={{ flex: 1 }}>{en.student_name} · {en.student_email}</span>
                    <span className={`badge ${ENROLL_BADGE[en.status]}`}>{ENROLL_LABEL[en.status]}</span>
                    {en.status !== 'approved' && <button className="btn btn-primary" disabled={busy === en.id} onClick={() => decide(en, 'approve')}>Aprovar</button>}
                    {en.status !== 'rejected' && <button className="btn btn-danger" disabled={busy === en.id} onClick={() => decide(en, 'reject')}>Recusar</button>}
                  </div>
                ))}
              </div>
              <h2 className="turma-form-title">Tarefas e submissões</h2>
              <ClassTasks classId={id} focusTask={params.get('tarefa')} />
            </>
          )}
        </>
      )}
    </Layout>
  )
}
