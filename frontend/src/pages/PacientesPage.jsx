import { useState, useEffect } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Layout from '../components/Layout'
import client from '../api/client'
import { useAuth } from '../contexts/AuthContext'
import { EIXO_A_LABELS, ORIGEM_LABELS, isGerado } from '../caseModel'

const COMPLEXITY_BADGE = { baixa: 'badge-green', media: 'badge-amber', alta: 'badge-red' }
const TABS = [
  { key: 'todos', label: 'Todos' },
  { key: 'gerados', label: 'Gerados por IA' },
  { key: 'manuais', label: 'Cadastrados manualmente' },
]

export default function PacientesPage() {
  const { user } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const tabParam = searchParams.get('origem')
  const tab = TABS.some(t => t.key === tabParam) ? tabParam : 'todos'
  function changeTab(key) {
    setSearchParams(key === 'todos' ? {} : { origem: key }, { replace: true })
  }
  const [patients, setPatients] = useState([])
  const [loading, setLoading]   = useState(true)
  const [error, setError]       = useState('')
  const [search, setSearch]     = useState('')
  const [filterArea, setFilterArea] = useState('')
  const [filterComp, setFilterComp] = useState('')
  const [knownAreas, setKnownAreas] = useState([])

  useEffect(() => {
    setLoading(true)
    setError('')
    const params = {}
    if (filterArea) params.eixo_a = filterArea
    if (filterComp) params.complexidade = filterComp
    client.get('/kb/patients', { params })
      .then(r => {
        const list = r.data?.patients || r.data || []
        setPatients(list)
        setKnownAreas(prev => [...new Set([...prev, ...list.flatMap(p => [p.eixo_a, p.eixo_a_secundario]).filter(Boolean)])])
      })
      .catch(() => setError('Não foi possível carregar os pacientes.'))
      .finally(() => setLoading(false))
  }, [filterArea, filterComp])

  async function handleDelete(e, p) {
    e.preventDefault()
    e.stopPropagation()
    const label = p.nome || `caso #${p.case_number}`
    if (!window.confirm(`Excluir permanentemente "${label}"? Sessões e relatórios de avaliação deste paciente também serão removidos. Esta ação não pode ser desfeita.`)) return
    try {
      await client.delete(`/kb/patients/${p.id}`)
      setPatients(prev => prev.filter(x => x.id !== p.id))
    } catch (err) {
      setError(err.response?.data?.detail || 'Não foi possível excluir o paciente.')
    }
  }

  // Opções de área: acumula o que já apareceu, senão o filtro some das opções depois de aplicado
  const areas = [...new Set([...knownAreas, ...patients.flatMap(p => [p.eixo_a, p.eixo_a_secundario]).filter(Boolean), filterArea].filter(Boolean))].sort()

  const counts = {
    todos: patients.length,
    gerados: patients.filter(isGerado).length,
    manuais: patients.filter(p => !isGerado(p)).length,
  }

  const filtered = patients.filter(p => {
    if (tab === 'gerados' && !isGerado(p)) return false
    if (tab === 'manuais' && isGerado(p)) return false
    if (!search) return true
    const q = search.toLowerCase()
    return (
      (p.nome || '').toLowerCase().includes(q) ||
      (p.eixo_a || '').toLowerCase().includes(q) ||
      (p.diagnostico_principal || '').toLowerCase().includes(q)
    )
  })

  return (
    <Layout title="Pacientes">
      {/* Abas por origem */}
      <div className="flex-row mb-16" style={{ gap: 8, flexWrap: 'wrap' }} role="tablist">
        {TABS.map(t => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={`btn ${tab === t.key ? 'btn-primary' : 'btn-outline'}`}
            onClick={() => changeTab(t.key)}
          >
            {t.label} ({counts[t.key]})
          </button>
        ))}
      </div>

      {/* Filters */}
      <div className="flex-row mb-24" style={{ flexWrap: 'wrap' }}>
        <div className="search-wrap" style={{ flex: '1 1 200px' }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>
          </svg>
          <input
            className="form-control search-input"
            placeholder="Buscar paciente..."
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>

        <select className="form-control" style={{ width: 180 }} value={filterArea} onChange={e => setFilterArea(e.target.value)}>
          <option value="">Todas as áreas</option>
          {areas.map(a => <option key={a} value={a}>{EIXO_A_LABELS[a] || a}</option>)}
        </select>

        <select className="form-control" style={{ width: 200 }} value={filterComp} onChange={e => setFilterComp(e.target.value)}>
          <option value="">Todas complexidades</option>
          <option value="baixa">Baixa</option>
          <option value="media">Média</option>
          <option value="alta">Alta</option>
        </select>

        {(search || filterArea || filterComp) && (
          <button className="btn btn-outline" onClick={() => { setSearch(''); setFilterArea(''); setFilterComp('') }}>
            Limpar filtros
          </button>
        )}
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      {loading ? (
        <div className="loading-wrap"><div className="spinner"/><span>Carregando pacientes...</span></div>
      ) : filtered.length === 0 ? (
        <div className="empty-state">
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>
          </svg>
          <p>Nenhum paciente encontrado.</p>
        </div>
      ) : (
        <>
          <p className="text-muted mb-16">{filtered.length} paciente{filtered.length !== 1 ? 's' : ''} encontrado{filtered.length !== 1 ? 's' : ''}</p>
          <div className="patient-grid">
            {filtered.map(p => {
              const compKey = (p.complexidade || '').toLowerCase()
              const areaLabel = EIXO_A_LABELS[p.eixo_a] || p.eixo_a
              const area2Label = p.eixo_a_secundario ? (EIXO_A_LABELS[p.eixo_a_secundario] || p.eixo_a_secundario) : null
              const sexoLabel = p.sexo === 'M' ? 'Masculino' : p.sexo === 'F' ? 'Feminino' : p.sexo
              return (
                <Link key={p.id} to={`/pacientes/${p.id}`} className="patient-card">
                  <div className="patient-card-name">{p.nome || 'Paciente virtual'}</div>
                  <div className="patient-card-meta">
                    {[p.idade ? `${p.idade} anos` : null, sexoLabel].filter(Boolean).join(' · ')}
                  </div>
                  <div className="flex-row" style={{ flexWrap: 'wrap', gap: 6 }}>
                    {areaLabel && <span className="badge badge-blue">{areaLabel}</span>}
                    {area2Label && <span className="badge badge-gray">{area2Label}</span>}
                    {p.origem && (
                      <span className={`badge ${isGerado(p) ? 'badge-amber' : 'badge-gray'}`}>
                        {ORIGEM_LABELS[p.origem] || p.origem}
                      </span>
                    )}
                    {p.complexidade && (
                      <span className={`badge ${COMPLEXITY_BADGE[compKey] || 'badge-gray'}`}>
                        {p.complexidade}
                      </span>
                    )}
                  </div>
                  {p.diagnostico_principal && (
                    <div style={{ marginTop: 10, fontSize: 12.5, color: 'var(--text-muted)', lineHeight: 1.4 }}>
                      {p.diagnostico_principal}
                    </div>
                  )}
                  {user?.role === 'admin' && (
                    <button
                      className="btn btn-danger"
                      style={{ marginTop: 12, fontSize: 12, padding: '4px 10px' }}
                      onClick={e => handleDelete(e, p)}
                    >
                      Excluir
                    </button>
                  )}
                </Link>
              )
            })}
          </div>
        </>
      )}
    </Layout>
  )
}
