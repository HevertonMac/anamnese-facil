import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'

const BADGE = { pending: 'badge-amber', approved: 'badge-green', rejected: 'badge-red' }
const LABEL = { pending: 'Aguardando aprovação', approved: 'Matriculado', rejected: 'Recusado' }

export default function MatriculaPage() {
  const [classes, setClasses] = useState([])
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')
  const approved = classes.some(c => c.my_enrollment === 'approved')

  const load = useCallback(async () => {
    try {
      const { data } = await client.get('/classes/open')
      setClasses(data)
      setError('')
    } catch (err) {
      setError(err.response?.data?.detail || 'Erro ao carregar turmas.')
    }
  }, [])

  useEffect(() => { load() }, [load])

  async function enroll(c) {
    setBusy(c.id)
    try {
      await client.post(`/classes/${c.id}/enroll`)
      await load()
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível solicitar a matrícula.')
    } finally {
      setBusy(null)
    }
  }

  async function cancel(c) {
    if (!window.confirm(`Cancelar o pedido de matrícula em "${c.title}"?`)) return
    setBusy(c.id)
    try {
      await client.delete(`/classes/enrollments/${c.my_enrollment_id}`)
      await load()
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível cancelar o pedido.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <Layout title="Minhas turmas">
      {error && <div className="alert alert-error">{error}</div>}
      {approved
        ? <div className="alert alert-success">Você está matriculado. <Link to="/pacientes">Ir para os pacientes</Link></div>
        : <div className="alert alert-warn">Para usar a plataforma, solicite matrícula em uma ou mais turmas abertas e aguarde a aprovação do professor.</div>}
      <div className="card">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Turma</th><th>Professores</th><th>Situação</th><th></th></tr></thead>
            <tbody>
              {classes.length === 0 && <tr><td colSpan={4}>Nenhuma turma aberta no momento.</td></tr>}
              {classes.map(c => (
                <tr key={c.id}>
                  <td>{c.my_enrollment === 'approved' ? <Link to={`/turmas/${c.id}`}>{c.title}</Link> : c.title}</td>
                  <td>{c.teachers.map(t => t.full_name).join(', ') || '—'}</td>
                  <td>{c.my_enrollment && <span className={`badge ${BADGE[c.my_enrollment]}`}>{LABEL[c.my_enrollment]}</span>}</td>
                  <td>
                    {(!c.my_enrollment || c.my_enrollment === 'rejected') && (
                      <button className="btn btn-primary" disabled={busy === c.id} onClick={() => enroll(c)}>
                        {c.my_enrollment === 'rejected' ? 'Solicitar novamente' : 'Solicitar matrícula'}
                      </button>
                    )}
                    {c.my_enrollment === 'pending' && (
                      <button className="btn btn-outline" disabled={busy === c.id} onClick={() => cancel(c)}>
                        Cancelar solicitação
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Layout>
  )
}
