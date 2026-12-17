import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'

import Icons from '../components/Icons.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import {
  DASHBOARD_NAVIGATION,
  getAvailableAgents,
  getRoleHomePath,
  getRoleLabel,
} from '../services/roles.js'

function getInitials(name = '') {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join('') || 'U'
}

function DashboardLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [isSidebarOpen, setSidebarOpen] = useState(false)
  const dashboardPath = getRoleHomePath(user.role)

  async function handleLogout() {
    try {
      await logout()
      navigate('/login', {
        replace: true,
        state: { notice: 'You have been signed out.' },
      })
    } catch (error) {
      navigate('/login', {
        replace: true,
        state: {
          notice: `You are signed out on this device. ${getApiErrorMessage(error)}`,
        },
      })
    }
  }

  const displayName = user.full_name || user.email
  const initials = getInitials(user.full_name || user.email)

  return (
    <div className="dashboard-shell">
      {isSidebarOpen && (
        <button
          aria-label="Close navigation"
          className="sidebar-backdrop"
          onClick={() => setSidebarOpen(false)}
          type="button"
        />
      )}
      <aside className={`dashboard-sidebar${isSidebarOpen ? ' is-open' : ''}`}>
        <NavLink
          className="dashboard-brand"
          onClick={() => setSidebarOpen(false)}
          to={dashboardPath}
        >
          <span className="brand-mark" aria-hidden="true">M</span>
          <span className="dashboard-brand-name">
            <strong>Multi-Agent</strong>
            <small>BUSINESS AUTOMATION</small>
          </span>
        </NavLink>

        <div className="sidebar-section-label">WORKSPACE</div>
        <nav aria-label="Main navigation" className="dashboard-nav">
          {DASHBOARD_NAVIGATION.map((item) => {
            const target = `${dashboardPath}${item.path}`
            return (
              <NavLink
                className={({ isActive }) =>
                  `dashboard-nav-link${isActive ? ' is-active' : ''}`
                }
                end={item.id === 'dashboard'}
                key={item.id}
                onClick={() => setSidebarOpen(false)}
                to={target}
              >
                <Icons name={item.icon} size={18} />
                <span>{item.label}</span>
                {item.id === 'agents' && (
                  <span
                    className="nav-count"
                    aria-label={`${getAvailableAgents(user.role).length} available agents`}
                  >
                    {getAvailableAgents(user.role).length}
                  </span>
                )}
              </NavLink>
            )
          })}
          {user.role === 'ADMIN' && (
            <NavLink
              className={({ isActive }) =>
                `dashboard-nav-link${isActive ? ' is-active' : ''}`
              }
              onClick={() => setSidebarOpen(false)}
              to={`${dashboardPath}/users`}
            >
              <Icons name="users" size={18} />
              <span>User Management</span>
            </NavLink>
          )}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-help-card">
            <span className="help-card-icon"><Icons name="shield" size={17} /></span>
            <strong>Your workspace</strong>
            <span>Access is tailored to your role.</span>
          </div>
          <div className="sidebar-profile">
            <span className="avatar avatar--sidebar">{initials}</span>
            <span className="sidebar-profile-copy">
              <strong>{displayName}</strong>
              <small>{getRoleLabel(user.role)}</small>
            </span>
            <button
              aria-label="Sign out"
              className="icon-button sidebar-logout"
              onClick={handleLogout}
              title="Sign out"
              type="button"
            >
              <Icons name="logout" size={18} />
            </button>
          </div>
        </div>
      </aside>

      <div className="dashboard-main">
        <header className="dashboard-topbar">
          <button
            aria-label={isSidebarOpen ? 'Close navigation' : 'Open navigation'}
            className="icon-button mobile-menu-button"
            onClick={() => setSidebarOpen((open) => !open)}
            type="button"
          >
            <Icons name={isSidebarOpen ? 'close' : 'menu'} size={21} />
          </button>
          <div className="topbar-context">
            <span className="topbar-overline">YOUR WORKSPACE</span>
            <strong>{getRoleLabel(user.role)} workspace</strong>
          </div>
          <div className="topbar-right">
            <span className="topbar-secure"><Icons name="shield" size={15} /> Secure session</span>
            <span className="avatar avatar--topbar">{initials}</span>
            <div className="topbar-user">
              <strong>{displayName}</strong>
              <small>{user.email}</small>
            </div>
            <button className="topbar-logout" onClick={handleLogout} type="button">
              <Icons name="logout" size={16} />
              <span>Sign out</span>
            </button>
          </div>
        </header>

        <div className="dashboard-content">
          <Outlet />
        </div>
        <footer className="dashboard-footer">
          <span>Multi-Agent AI</span>
          <span>Business automation, thoughtfully connected.</span>
        </footer>
      </div>
    </div>
  )
}

export default DashboardLayout
