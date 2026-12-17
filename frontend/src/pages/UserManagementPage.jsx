import { useEffect, useState } from 'react'

import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import {
  createManagedUser,
  fetchManagedUsers,
  updateManagedUser,
} from '../services/userManagement.js'
import { getRoleLabel, USER_ROLES } from '../services/roles.js'

const EMPTY_FORM = {
  full_name: '',
  email: '',
  password: '',
  role: 'EMPLOYEE',
}

function managementErrorMessage(error) {
  if (error.response?.status === 403) {
    return 'Only administrators can manage user accounts.'
  }
  if (error.response?.status === 401) {
    return 'Your session has expired. Please sign in again.'
  }
  return getApiErrorMessage(error)
}

function UserManagementPage() {
  const { user: currentUser } = useAuth()
  const [users, setUsers] = useState([])
  const [roleDrafts, setRoleDrafts] = useState({})
  const [form, setForm] = useState(EMPTY_FORM)
  const [isLoading, setIsLoading] = useState(true)
  const [isCreating, setIsCreating] = useState(false)
  const [workingUserId, setWorkingUserId] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    let active = true
    fetchManagedUsers()
      .then((items) => {
        if (active) setUsers(items)
      })
      .catch((error) => {
        if (active) setErrorMessage(managementErrorMessage(error))
      })
      .finally(() => {
        if (active) setIsLoading(false)
      })

    return () => {
      active = false
    }
  }, [])

  function updateForm(event) {
    const { name, value } = event.target
    setForm((current) => ({ ...current, [name]: value }))
  }

  async function handleCreateUser(event) {
    event.preventDefault()
    setErrorMessage('')
    setNotice('')
    setIsCreating(true)

    try {
      const created = await createManagedUser(form)
      setUsers((current) => [...current, created].sort((a, b) => a.email.localeCompare(b.email)))
      setForm(EMPTY_FORM)
      setNotice(`Created ${created.full_name} with the ${getRoleLabel(created.role)} role.`)
    } catch (error) {
      setErrorMessage(managementErrorMessage(error))
    } finally {
      setIsCreating(false)
    }
  }

  async function saveRole(account) {
    const role = roleDrafts[account.id] || account.role
    if (role === account.role) return

    setErrorMessage('')
    setNotice('')
    setWorkingUserId(account.id)
    try {
      const updated = await updateManagedUser(account.id, { role })
      setUsers((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      )
      setRoleDrafts((current) => {
        const next = { ...current }
        delete next[account.id]
        return next
      })
      setNotice(`Updated ${updated.full_name}'s role to ${getRoleLabel(updated.role)}.`)
    } catch (error) {
      setErrorMessage(managementErrorMessage(error))
    } finally {
      setWorkingUserId(null)
    }
  }

  async function toggleAccountStatus(account) {
    setErrorMessage('')
    setNotice('')
    setWorkingUserId(account.id)
    try {
      const updated = await updateManagedUser(account.id, {
        is_active: !account.is_active,
      })
      setUsers((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      )
      setNotice(
        `${updated.full_name}'s account is now ${updated.is_active ? 'active' : 'inactive'}.`,
      )
    } catch (error) {
      setErrorMessage(managementErrorMessage(error))
    } finally {
      setWorkingUserId(null)
    }
  }

  return (
    <div className="dashboard-page user-management-page">
      <div className="page-heading">
        <div>
          <span className="section-kicker">ADMINISTRATION</span>
          <h1>User management</h1>
          <p>Create accounts, assign workspace roles, and manage account access.</p>
        </div>
      </div>

      {errorMessage && (
        <p className="form-message form-message--error" role="alert">
          {errorMessage}
        </p>
      )}
      {notice && (
        <p className="form-message form-message--success" role="status">
          {notice}
        </p>
      )}

      <div className="user-management-grid">
        <section aria-labelledby="create-user-heading" className="user-management-panel">
          <span className="section-kicker">NEW ACCOUNT</span>
          <h2 id="create-user-heading">Create a user</h2>
          <p>Set an initial password and choose the user's workspace role.</p>
          <form className="user-create-form" onSubmit={handleCreateUser}>
            <div className="form-field">
              <label htmlFor="managed-user-name">Full name</label>
              <input
                autoComplete="name"
                id="managed-user-name"
                name="full_name"
                onChange={updateForm}
                required
                value={form.full_name}
              />
            </div>
            <div className="form-field">
              <label htmlFor="managed-user-email">Email address</label>
              <input
                autoComplete="email"
                id="managed-user-email"
                name="email"
                onChange={updateForm}
                required
                type="email"
                value={form.email}
              />
            </div>
            <div className="form-field">
              <label htmlFor="managed-user-password">Initial password</label>
              <input
                autoComplete="new-password"
                id="managed-user-password"
                minLength={8}
                name="password"
                onChange={updateForm}
                required
                type="password"
                value={form.password}
              />
            </div>
            <div className="form-field">
              <label htmlFor="managed-user-role">Role</label>
              <select
                id="managed-user-role"
                name="role"
                onChange={updateForm}
                value={form.role}
              >
                {USER_ROLES.map((role) => (
                  <option key={role} value={role}>{getRoleLabel(role)}</option>
                ))}
              </select>
            </div>
            <button className="primary-button user-create-button" disabled={isCreating} type="submit">
              {isCreating ? 'Creating account…' : 'Create account'}
            </button>
          </form>
        </section>

        <section aria-labelledby="managed-users-heading" className="user-management-panel">
          <div className="user-list-heading">
            <div>
              <span className="section-kicker">WORKSPACE ACCESS</span>
              <h2 id="managed-users-heading">Users</h2>
            </div>
            <span className="page-count">
              {users.length} {users.length === 1 ? 'account' : 'accounts'}
            </span>
          </div>
          {isLoading ? (
            <div className="user-list-state" role="status">Loading users…</div>
          ) : users.length ? (
            <div className="user-table-wrapper">
              <table className="user-management-table">
                <thead>
                  <tr>
                    <th scope="col">User</th>
                    <th scope="col">Role</th>
                    <th scope="col">Status</th>
                    <th scope="col">Access</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((account) => {
                    const isCurrentUser = account.id === currentUser.id
                    const isWorking = workingUserId === account.id
                    const selectedRole = roleDrafts[account.id] || account.role
                    return (
                      <tr key={account.id}>
                        <td>
                          <strong>{account.full_name}</strong>
                          <small>{account.email}</small>
                          {isCurrentUser && <small className="user-self-label">You</small>}
                        </td>
                        <td>
                          <div className="user-role-controls">
                            <select
                              aria-label={`Role for ${account.full_name}`}
                              disabled={isCurrentUser || isWorking}
                              onChange={(event) =>
                                setRoleDrafts((current) => ({
                                  ...current,
                                  [account.id]: event.target.value,
                                }))
                              }
                              value={selectedRole}
                            >
                              {USER_ROLES.map((role) => (
                                <option key={role} value={role}>{getRoleLabel(role)}</option>
                              ))}
                            </select>
                            <button
                              className="user-action-button"
                              disabled={isCurrentUser || isWorking || selectedRole === account.role}
                              onClick={() => saveRole(account)}
                              type="button"
                            >
                              Save
                            </button>
                          </div>
                        </td>
                        <td>
                          <span className={`user-status-pill${account.is_active ? ' is-active' : ' is-inactive'}`}>
                            {account.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td>
                          <button
                            className="user-action-button"
                            disabled={isCurrentUser || isWorking}
                            onClick={() => toggleAccountStatus(account)}
                            type="button"
                          >
                            {account.is_active ? 'Deactivate' : 'Activate'}
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              <p className="user-management-note">
                Your own role and account status are locked here to protect administrator access.
              </p>
            </div>
          ) : (
            <div className="user-list-state">No user accounts found.</div>
          )}
        </section>
      </div>
    </div>
  )
}

export default UserManagementPage
