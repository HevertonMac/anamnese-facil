import { useEffect, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import client from '../api/client'

const Loading = () => (
  <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh', color: '#64748b' }}>
    Carregando...
  </div>
)

// Aluno só usa a plataforma com ao menos uma matrícula aprovada; sem ela vai para /matricula.
function useEnrolled(needed) {
  const [enrolled, setEnrolled] = useState(needed ? null : true)
  useEffect(() => {
    if (!needed) return
    let alive = true
    client.get('/classes/mine')
      .then(r => alive && setEnrolled(r.data.some(c => c.my_enrollment === 'approved')))
      .catch(() => alive && setEnrolled(true)) // falha de rede não tranca o aluno; o backend também valida
    return () => { alive = false }
  }, [needed])
  return enrolled
}

export default function PrivateRoute({ children, roles, skipEnrollment = false }) {
  const { user, loading } = useAuth()
  const enrolled = useEnrolled(!loading && user?.role === 'student' && !skipEnrollment)
  if (loading) return <Loading />
  if (!user) return <Navigate to="/login" replace />
  if (roles && !roles.includes(user.role)) return <Navigate to="/pacientes" replace />
  if (user.role === 'student' && !skipEnrollment) {
    if (enrolled === null) return <Loading />
    if (!enrolled) return <Navigate to="/matricula" replace />
  }
  return children
}
