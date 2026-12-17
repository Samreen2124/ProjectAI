import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import AuthLayout from '../layouts/AuthLayout.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import { getRoleHomePath } from '../services/roles.js'

function LoginPage() {
  const { authError, login } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setIsSubmitting(true)

    try {
      const user = await login({ email: email.trim(), password })
      navigate(getRoleHomePath(user.role), { replace: true })
    } catch (requestError) {
      setError(getApiErrorMessage(requestError))
    } finally {
      setIsSubmitting(false)
    }
  }

  const registrationNotice = location.state?.notice

  return (
    <AuthLayout>
      <div className="form-heading">
        <p className="eyebrow">Welcome back</p>
        <h1>Sign in to your account</h1>
        <p>Use your work email to continue to your secure workspace.</p>
      </div>

      {registrationNotice && (
        <p className="form-message form-message--success" role="status">
          {registrationNotice}
        </p>
      )}
      {(error || authError) && (
        <p className="form-message form-message--error" role="alert">
          {error || authError}
        </p>
      )}

      <form className="auth-form" onSubmit={handleSubmit}>
        <div className="form-field">
          <label htmlFor="login-email">Work email</label>
          <input
            autoComplete="email"
            autoFocus
            id="login-email"
            name="email"
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@company.com"
            required
            type="email"
            value={email}
          />
        </div>

        <div className="form-field">
          <label htmlFor="login-password">Password</label>
          <input
            autoComplete="current-password"
            id="login-password"
            name="password"
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter your password"
            required
            type="password"
            value={password}
          />
        </div>

        <button className="primary-button" disabled={isSubmitting} type="submit">
          {isSubmitting ? 'Signing in…' : 'Sign in'}
          {!isSubmitting && <span aria-hidden="true">→</span>}
        </button>
      </form>

      <p className="auth-switch">
        New to the platform? <Link to="/register">Create an account</Link>
      </p>
      <p className="form-security-note">
        Your password is sent securely for authentication and is never saved in
        browser storage.
      </p>
    </AuthLayout>
  )
}

export default LoginPage
