import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider } from './contexts/AuthContext'
import TurmasPage from './pages/TurmasPage'
import AnamnesePage from './pages/AnamnesePage'
import ClassPage from './pages/ClassPage'
import MatriculaPage from './pages/MatriculaPage'
import SessionExpiredModal from './components/SessionExpiredModal'
import PrivateRoute from './components/PrivateRoute'
import LoginPage from './pages/LoginPage'
import InicioPage from './pages/InicioPage'
import PacientesPage from './pages/PacientesPage'
import PacienteDetalhe from './pages/PacienteDetalhe'
import BuscaSemanticaPage from './pages/BuscaSemanticaPage'
import GerarPacientePage from './pages/GerarPacientePage'
import CadastrarPacientePage from './pages/CadastrarPacientePage'
import ChatPage from './pages/ChatPage'
import UsuariosPage from './pages/UsuariosPage'
import { STAFF, isStaff } from './roles'
import { useAuth } from './contexts/AuthContext'

// Docente vê o Início; aluno vai direto para as tarefas (PrivateRoute já cuida da matrícula).
function Home() {
  const { user } = useAuth()
  return isStaff(user) ? <InicioPage /> : <Navigate to="/chat" replace />
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/" element={<PrivateRoute><Home /></PrivateRoute>} />
      <Route path="/pacientes" element={<PrivateRoute><PacientesPage /></PrivateRoute>} />
      <Route path="/pacientes/:id/editar" element={<PrivateRoute roles={['admin']}><CadastrarPacientePage /></PrivateRoute>} />
      <Route path="/pacientes/:id" element={<PrivateRoute><PacienteDetalhe /></PrivateRoute>} />
      <Route path="/busca" element={<PrivateRoute roles={STAFF}><BuscaSemanticaPage /></PrivateRoute>} />
      <Route path="/gerar" element={<PrivateRoute roles={STAFF}><GerarPacientePage /></PrivateRoute>} />
      <Route path="/cadastrar" element={<PrivateRoute roles={STAFF}><CadastrarPacientePage /></PrivateRoute>} />
      <Route path="/turmas" element={<PrivateRoute roles={STAFF}><TurmasPage /></PrivateRoute>} />
      <Route path="/tarefas/:assignmentId" element={<PrivateRoute roles={['student']}><AnamnesePage /></PrivateRoute>} />
      <Route path="/tarefas/:assignmentId/revisao" element={<PrivateRoute roles={STAFF}><AnamnesePage review /></PrivateRoute>} />
      <Route path="/turmas/:id" element={<PrivateRoute><ClassPage /></PrivateRoute>} />
      <Route path="/matricula" element={<PrivateRoute roles={['student']} skipEnrollment><MatriculaPage /></PrivateRoute>} />
      <Route path="/usuarios" element={<PrivateRoute roles={STAFF}><UsuariosPage /></PrivateRoute>} />
      <Route path="/chat" element={<PrivateRoute><ChatPage /></PrivateRoute>} />
      <Route path="/chat/:sessionId" element={<PrivateRoute><ChatPage /></PrivateRoute>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
        <SessionExpiredModal />
      </AuthProvider>
    </BrowserRouter>
  )
}
