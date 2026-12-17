import { Navigate, Outlet, useLocation, useParams } from 'react-router-dom'

import { useAuth } from '../context/AuthContext.jsx'
import {
  canAccessAgent,
  getRoleHomePath,
} from '../services/roles.js'

function RouteLoading() {
  return (
    <main className="route-loading" role="status">
      <span className="loading-mark" aria-hidden="true" />
      <span>Checking your session…</span>
    </main>
  )
}

export function ProtectedRoute() {
  const { isLoading, user } = useAuth()
  const location = useLocation()

  if (isLoading) {
    return <RouteLoading />
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  return <Outlet />
}

export function PublicOnlyRoute() {
  const { isLoading, user } = useAuth()

  if (isLoading) {
    return <RouteLoading />
  }

  if (user) {
    return <Navigate to={getRoleHomePath(user.role)} replace />
  }

  return <Outlet />
}

export function WorkspaceRoleRoute() {
  const { user } = useAuth()
  const { role } = useParams()

  if (role !== user.role.toLowerCase()) {
    return <Navigate to={getRoleHomePath(user.role)} replace />
  }

  return <Outlet />
}

export function AdminRoleRoute() {
  const { user } = useAuth()

  if (user.role !== 'ADMIN') {
    return <Navigate to={getRoleHomePath(user.role)} replace />
  }

  return <Outlet />
}

export function AgentAccessRoute() {
  const { user } = useAuth()
  const { agentId } = useParams()

  if (!canAccessAgent(user.role, agentId)) {
    return <Navigate to={getRoleHomePath(user.role)} replace />
  }

  return <Outlet />
}
