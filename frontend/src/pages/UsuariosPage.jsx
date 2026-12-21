import { useCallback, useEffect, useState } from 'react'
import Layout from '../components/Layout'
import client from '../api/client'
import { useAuth } from '../contexts/AuthContext'
import { APPROVABLE, ROLE_LABELS } from '../roles'

const STATUS_BADGE = { active: 'badge-green', disabled: 'badge-gray', pending: 'badge-amber', rejected: 'badge-red' }
const STATUS_LABEL = { active: 'Ativo', disabled: 'Desativado', pending: 'Pendente', rejected: 'Recusado' }

export default function UsuariosPage() {
  const { user: me } = useAuth()
  const manageable = APPROVABLE[me?.role] || []
  const [tab, setTab] = useState('requests')
  const [requests, setRequests] = useState([])
  const [users, setUsers] = useState([])
  const [rejected, setRejected] = useState([])
  const [chosen, setChosen] = useState({}) // id -> papel escolhido na aprovação
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [r, u, x] = await Promise.all([
        client.get('/users/requests'),
        client.get('/users'),
        client.get('/users/requests', { params: { status: 'rejected' } }),
      ])
      setRequests(r.data)
      setUsers(u.data)
      setRejected(x.data)
      setError('')
    } catch (err) {
      setError(err.response?.data?.detail || 'Erro ao carregar usuários.')
    }
  }, [])

  useEffect(() => { load() }, [load])

  async function act(id, fn) {
    setBusy(id)
    try {
      await fn()
      await load()
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível concluir a ação.')
    } finally {
      setBusy(null)
    }
  }

  const approve = (u) => act(u.id, () =>
    client.post(`/users/${u.id}/approve`, { role: chosen[u.id] || u.requested_role }))
  const reject = (u) => act(u.id, () => client.post(`/users/${u.id}/reject`))
  const reopen = (u) => act(u.id, () => client.post(`/users/${u.id}/reopen`))
  const toggle = (u) => act(u.id, () =>
    client.patch(`/users/${u.id}`, { status: u.status === 'active' ? 'disabled' : 'active' }))
  const remove = (u) => {
    if (!window.confirm(`Excluir definitivamente ${u.full_name} (${u.email})? As simulações dessa conta também serão apagadas. Esta ação não pode ser desfeita.`)) return
    return act(u.id, () => client.delete(`/users/${u.id}`))
  }
  const changeRole =(u, role) => act(u.id, () => client.patch(`/users/${u.id}`, { role }))

  return (
    <Layout title="Usuários">
      <div className="flex-row mb-16" style={{ gap: 8 }} role="tablist">
        <button role="tab" aria-selected={tab === 'requests'}
          className={`btn ${tab === 'requests' ? 'btn-primary' : 'btn-outline'}`} onClick={() => setTab('requests')}>
          Solicitações ({requests.length})
        </button>
        <button role="tab" aria-selected={tab === 'users'}
          className={`btn ${tab === 'users' ? 'btn-primary' : 'btn-outline'}`} onClick={() => setTab('users')}>
          Usuários ({users.length})
        </button>
        <button role="tab" aria-selected={tab === 'rejected'}
          className={`btn ${tab === 'rejected' ? 'btn-primary' : 'btn-outline'}`} onClick={() => setTab('rejected')}>
          Recusadas ({rejected.length})
        </button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="card">
        <div className="table-wrap">
          {tab === 'requests' ? (
            <table>
              <thead><tr><th>Nome</th><th>E-mail</th><th>Perfil pedido</th><th>Conceder como</th><th></th></tr></thead>
              <tbody>
                {requests.length === 0 && <tr><td colSpan={5}>Nenhuma solicitação pendente.</td></tr>}
                {requests.map(u => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>{ROLE_LABELS[u.requested_role] || u.requested_role}</td>
                    <td>
                      <select className="form-control" value={chosen[u.id] || u.requested_role}
                        onChange={e => setChosen({ ...chosen, [u.id]: e.target.value })}>
                        {manageable.map(r => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                      </select>
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <button className="btn btn-primary" disabled={busy === u.id} onClick={() => approve(u)}>Aprovar</button>{' '}
                      <button className="btn btn-danger" disabled={busy === u.id} onClick={() => reject(u)}>Recusar</button>{' '}
                      <button className="btn btn-outline" disabled={busy === u.id} onClick={() => remove(u)}>Excluir</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : tab === 'rejected' ? (
            <table>
              <thead><tr><th>Nome</th><th>E-mail</th><th>Perfil pedido</th><th></th></tr></thead>
              <tbody>
                {rejected.length === 0 && <tr><td colSpan={4}>Nenhuma solicitação recusada.</td></tr>}
                {rejected.map(u => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>{ROLE_LABELS[u.requested_role] || u.requested_role}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <button className="btn btn-primary" disabled={busy === u.id} onClick={() => approve(u)}>Aprovar</button>{' '}
                      <button className="btn btn-outline" disabled={busy === u.id} onClick={() => reopen(u)}>Reabrir como pendente</button>{' '}
                      <button className="btn btn-danger" disabled={busy === u.id} onClick={() => remove(u)}>Excluir</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table>
              <thead><tr><th>Nome</th><th>E-mail</th><th>Perfil</th><th>Status</th><th></th></tr></thead>
              <tbody>
                {users.length === 0 && <tr><td colSpan={5}>Nenhum usuário.</td></tr>}
                {users.map(u => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>
                      <select className="form-control" value={u.role} disabled={busy === u.id}
                        onChange={e => changeRole(u, e.target.value)}>
                        {manageable.map(r => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                      </select>
                    </td>
                    <td><span className={`badge ${STATUS_BADGE[u.status] || 'badge-gray'}`}>{STATUS_LABEL[u.status] || u.status}</span></td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <button className="btn btn-outline" disabled={busy === u.id} onClick={() => toggle(u)}>
                        {u.status === 'active' ? 'Desativar' : 'Reativar'}
                      </button>{' '}
                      <button className="btn btn-danger" disabled={busy === u.id} onClick={() => remove(u)}>Excluir</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </Layout>
  )
}
