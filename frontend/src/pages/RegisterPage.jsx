import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import AuthLayout from '../layouts/AuthLayout.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'

function RegisterPage() {
  const { register } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState({
    fullName: '',
    email: '',
    password: '',
    passwordConfirm: '',
  })
  const [error, setError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  function updateField(event) {
    const { name, value } = event.target
    setForm((current) => ({ ...current, [name]: value }))
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')

    if (form.password.length < 8) {
      setError('Use a password with at least 8 characters.')
      return
    }
    if (form.password !== form.passwordConfirm) {
      setError('Your passwords do not match.')
      return
    }

    setIsSubmitting(true)
    try {
      await register({
        full_name: form.fullName.trim(),
        email: form.email.trim(),
        password: form.password,
        password_confirm: form.passwordConfirm,
      })
      navigate('/login', {
        replace: true,
        state: { notice: 'Your account is ready. Sign in to continue.' },
      })
    } catch (requestError) {
      setError(getApiErrorMessage(requestError))
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <AuthLayout>
      <div className="form-heading">
        <p className="eyebrow">Get started</p>
        <h1>Create your account</h1>
        <p>Set up your profile to access the Multi-Agent AI platform.</p>
      </div>

      {error && (
        <p className="form-message form-message--error" role="alert">
          {error}
        </p>
      )}

      <form className="auth-form auth-form--compact" onSubmit={handleSubmit}>
        <div className="form-field">
          <label htmlFor="register-name">Full name</label>
          <input
            autoComplete="name"
            id="register-name"
            maxLength={150}
            name="fullName"
            onChange={updateField}
            placeholder="Your full name"
            required
            value={form.fullName}
          />
        </div>

        <div className="form-field">
          <label htmlFor="register-email">Work email</label>
          <input
            autoComplete="email"
            id="register-email"
            name="email"
            onChange={updateField}
            placeholder="you@company.com"
            required
            type="email"
            value={form.email}
          />
        </div>

        <div className="form-field">
          <label htmlFor="register-password">Password</label>
          <input
            autoComplete="new-password"
            id="register-password"
            minLength={8}
            name="password"
            onChange={updateField}
            placeholder="At least 8 characters"
            required
            type="password"
            value={form.password}
          />
        </div>

        <div className="form-field">
          <label htmlFor="register-password-confirm">Confirm password</label>
          <input
            autoComplete="new-password"
            id="register-password-confirm"
            name="passwordConfirm"
            onChange={updateField}
            placeholder="Enter your password again"
            required
            type="password"
            value={form.passwordConfirm}
          />
        </div>

        <button className="primary-button" disabled={isSubmitting} type="submit">
          {isSubmitting ? 'Creating account…' : 'Create account'}
          {!isSubmitting && <span aria-hidden="true">→</span>}
        </button>
      </form>

      <p className="auth-switch">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
      <p className="form-security-note">
        New accounts start with the Employee role. Your password is never stored
        in browser storage.
      </p>
    </AuthLayout>
  )
}

export default RegisterPage
