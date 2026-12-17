import { Navigate, Route, Routes, useParams } from 'react-router-dom'

import {
  AdminRoleRoute,
  AgentAccessRoute,
  ProtectedRoute,
  PublicOnlyRoute,
  WorkspaceRoleRoute,
} from './components/ProtectedRoute.jsx'
import { useAuth } from './context/AuthContext.jsx'
import DashboardLayout from './layouts/DashboardLayout.jsx'
import AgentPage from './pages/AgentPage.jsx'
import AgentsPage from './pages/AgentsPage.jsx'
import EmailAgentPage from './pages/EmailAgentPage.jsx'
import FinanceInvoicePage from './pages/FinanceInvoicePage.jsx'
import ITHelpdeskPage from './pages/ITHelpdeskPage.jsx'
import LoginPage from './pages/LoginPage.jsx'
import RegisterPage from './pages/RegisterPage.jsx'
import ResumeScreeningPage from './pages/ResumeScreeningPage.jsx'
import WorkspacePage from './pages/WorkspacePage.jsx'
import WorkspaceSectionPage from './pages/WorkspaceSectionPage.jsx'
import UserManagementPage from './pages/UserManagementPage.jsx'
import { getRoleHomePath } from './services/roles.js'

function HomeRedirect() {
  const { isLoading, user } = useAuth()

  if (isLoading) {
    return <div className="route-loading" role="status">Restoring your session…</div>
  }

  return <Navigate to={user ? getRoleHomePath(user.role) : '/login'} replace />
}

function AgentWorkspacePage() {
  const { agentId } = useParams()
  if (agentId === 'email-intelligence') return <EmailAgentPage />
  if (agentId === 'hr-resume-screening') return <ResumeScreeningPage />
  if (agentId === 'finance-invoice-processing') return <FinanceInvoicePage />
  if (agentId === 'it-helpdesk') return <ITHelpdeskPage />
  return <AgentPage />
}

function App() {
  return (
    <Routes>
      <Route element={<PublicOnlyRoute />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
      </Route>
      <Route element={<ProtectedRoute />}>
        <Route element={<DashboardLayout />}>
          <Route element={<WorkspaceRoleRoute />}>
            <Route path="/workspace/:role" element={<WorkspacePage />} />
            <Route element={<AdminRoleRoute />}>
              <Route
                path="/workspace/:role/users"
                element={<UserManagementPage />}
              />
            </Route>
            <Route path="/workspace/:role/agents" element={<AgentsPage />} />
            <Route
              element={<AgentAccessRoute />}
              path="/workspace/:role/agents/:agentId"
            >
              <Route index element={<AgentWorkspacePage />} />
            </Route>
            <Route
              path="/workspace/:role/activity"
              element={<WorkspaceSectionPage section="activity" />}
            />
            <Route
              path="/workspace/:role/profile"
              element={<WorkspaceSectionPage section="profile" />}
            />
            <Route
              path="/workspace/:role/settings"
              element={<WorkspaceSectionPage section="settings" />}
            />
          </Route>
        </Route>
      </Route>
      <Route path="/" element={<HomeRedirect />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default App
