import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'
import { useAuth } from '../contexts/AuthContext'
import { fmtDue } from '../components/StudentTasks'

const STATE_BADGE = { in_progress: 'badge-amber', done: 'badge-green' }
const STATE_LABEL = { in_progress: 'Em andamento', done: 'Encerrada' }

const PENDING_CARDS = [
  {
    key: 'enrollments', title: 'Matrículas aguardando aprovação', empty: 'Nenhuma matrícula pendente.',
    action: 'Revisar',
    link: (i) => `/turmas?turma=${i.class_id}&painel=alunos`,
    detail: (i) => i.class_title,
  },
  {
    key: 'not_started', title: 'Prazo em até 3 dias e não iniciaram', empty: 'Ninguém com prazo próximo sem começar.',
    action: 'Ver tarefa',
    link: (i) => `/turmas?turma=${i.class_id}&painel=tarefas&tarefa=${i.task_id}`,
    detail: (i) => `${i.task_title} · prazo ${fmtDue(i.due_at)}`,
  },
  {
    key: 'unassigned', title: 'Alunos sem paciente em tarefa aberta', empty: 'Todos os alunos têm paciente.',
    action: 'Atribuir',
    link: (i) => `/turmas?turma=${i.class_id}&painel=tarefas&tarefa=${i.task_id}`,
    detail: (i) => `${i.task_title} · ${i.class_title}`,
  },
]

const fmtDate = (iso) => new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const taskLink = (t) => `/turmas?turma=${t.class_id}&painel=tarefas&tarefa=${t.id}`

function Section({ title, children, aside }) {
  return (
    <div className="card mb-24">
      <div className="task-head mb-16">
        <h2 style={{ fontFamily: "'DM Sans',sans-serif", fontSize: 16, fontWeight: 700, margin: 0 }}>{title}</h2>
        {aside}
      </div>
      {children}
    </div>
  )
}

function Empty({ children }) {
  return <p className="text-muted" style={{ margin: 0 }}>{children}</p>
}

function PendingCards({ pending }) {
  const [open, setOpen] = useState(null)
  const group = open && pending[open]
  const card = PENDING_CARDS.find(c => c.key === open)
  return (
    <div className="mb-24">
      <div className="grid-4" style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}>
        {PENDING_CARDS.map(c => {
          const count = pending[c.key].count
          return (
            <button key={c.key} type="button" className="stat-card" aria-expanded={open === c.key}
              style={{ textAlign: 'left', cursor: 'pointer', font: 'inherit', borderColor: open === c.key ? 'var(--blue-i)' : undefined }}
              onClick={() => setOpen(open === c.key ? null : c.key)}>
              <div className="stat-value" style={count > 0 ? undefined : { color: 'var(--text-muted)' }}>{count}</div>
              <div className="stat-label">{c.title}</div>
            </button>
          )
        })}
      </div>
      {group && (
        <div className="card" style={{ marginTop: 12 }}>
          {group.count === 0 ? <Empty>{card.empty}</Empty> : (
            <>
              {group.items.map((i, n) => (
                <div key={`${i.student_id}-${i.task_id || i.class_id}-${n}`} className="flex-row" style={{ gap: 12, padding: '6px 0' }}>
                  <span style={{ flex: 1 }}>
                    <strong>{i.student_name}</strong>
                    <span className="text-muted"> · {card.detail(i)}</span>
                  </span>
                  <Link className="btn btn-outline" to={card.link(i)}>{card.action}</Link>
                </div>
              ))}
              {group.count > group.items.length && (
                <p className="text-muted" style={{ margin: '8px 0 0', fontSize: 12.5 }}>
                  Mostrando {group.items.length} de {group.count}.
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

export default function InicioPage() {
  const { user } = useAuth()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    setError('')
    client.get('/home/teacher')
      .then(r => setData(r.data))
      .catch(() => setError('Não foi possível carregar a tela inicial.'))
  }, [])

  useEffect(() => { load() }, [load])

  const firstName = (user?.full_name || '').split(' ')[0]

  return (
    <Layout title="Início">
      <div className="task-head mb-24">
        <div>
          <h2 style={{ fontFamily: "'DM Sans',sans-serif", fontSize: 20, fontWeight: 700, margin: 0 }}>
            Olá{firstName ? `, ${firstName}` : ''}
          </h2>
          <span className="text-muted">O que precisa da sua atenção e como estão as turmas.</span>
        </div>
        <div className="flex-row">
          <Link className="btn btn-primary" to="/turmas?nova_tarefa=1">Nova tarefa</Link>
          <Link className="btn btn-outline" to="/gerar">Gerar paciente</Link>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          {error} <button className="btn btn-outline" style={{ marginLeft: 8 }} onClick={load}>Tentar de novo</button>
        </div>
      )}
      {!data && !error && <div className="loading-wrap"><div className="spinner" /><span>Carregando...</span></div>}

      {data && !data.has_classes && (
        <div className="card empty-state mb-24">
          <p style={{ marginBottom: 12 }}>
            {user?.role === 'teacher' ? 'Você ainda não é responsável por nenhuma turma.' : 'Ainda não há turmas cadastradas.'}
          </p>
          <Link className="btn btn-primary" to="/turmas">Criar uma turma</Link>
        </div>
      )}

      {data && data.has_classes && (
        <>
          <PendingCards pending={data.pending} />

          <Section title="Tarefas em andamento" aside={<Link className="btn btn-outline" to="/turmas">Ver turmas</Link>}>
            {data.tasks.length === 0 ? (
              <Empty>Nenhuma tarefa aberta. Crie uma tarefa para atribuir pacientes aos alunos.</Empty>
            ) : data.tasks.map(t => (
              <div className="task-card" key={t.id}>
                <div className="task-head">
                  <div>
                    <Link to={taskLink(t)}><strong>{t.title}</strong></Link>{' '}
                    {t.overdue && <span className="badge badge-red">Prazo vencido</span>}
                    <div className="task-meta">
                      {t.class_title} · {t.due_at ? `prazo ${fmtDue(t.due_at)}` : 'sem prazo'} · {t.done_count}/{t.total} submetidas
                    </div>
                  </div>
                </div>
                <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={t.total} aria-valuenow={t.done_count}
                  aria-label={`${t.done_count} de ${t.total} anamneses submetidas`}>
                  <span style={{ width: t.total ? `${(t.done_count / t.total) * 100}%` : 0 }} />
                </div>
              </div>
            ))}
          </Section>

          <Section title="Conversas recentes dos alunos">
            {data.recent.length === 0 ? (
              <Empty>Ainda não há conversas em tarefas. Elas aparecem aqui quando os alunos começarem.</Empty>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Aluno</th><th>Paciente</th><th>Data</th><th>Perguntas</th><th>Situação</th><th></th></tr></thead>
                  <tbody>
                    {data.recent.map(c => (
                      <tr key={c.session_id}>
                        <td>{c.student_name}<div className="task-meta">{c.task_title}</div></td>
                        <td>Caso {c.case_number} — {c.patient_name}</td>
                        <td>{fmtDate(c.started_at)}</td>
                        <td>{c.questions}</td>
                        <td><span className={`badge ${STATE_BADGE[c.state]}`}>{STATE_LABEL[c.state]}</span></td>
                        <td><Link className="btn btn-outline" to={`/chat/${c.session_id}`}>Ler conversa</Link></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
        </>
      )}

      {data?.system && (
        <div className="grid-4" style={{ gridTemplateColumns: 'repeat(2, 1fr)', maxWidth: 480 }}>
          <div className="stat-card"><div className="stat-value">{data.system.total_chunks}</div><div className="stat-label">Fragmentos indexados</div></div>
          <div className="stat-card"><div className="stat-value">{data.system.embedding_coverage}%</div><div className="stat-label">Cobertura KB</div></div>
        </div>
      )}
    </Layout>
  )
}
