import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'

import {
  AUTH_EXPIRED_EVENT,
  clearAuthTokens,
  getAuthTokens,
  storeAuthTokens,
} from '../services/api.js'
import {
  fetchProfile,
  getApiErrorMessage,
  loginWithEmail,
  registerAccount,
  revokeRefreshToken,
} from '../services/auth.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [isLoading, setIsLoading] = useState(true)
  const [authError, setAuthError] = useState('')

  useEffect(() => {
    let active = true
    const handleExpiredSession = () => {
      if (active) {
        setUser(null)
        setAuthError('Your session expired. Please sign in again.')
      }
    }

    window.addEventListener(AUTH_EXPIRED_EVENT, handleExpiredSession)

    const tokens = getAuthTokens()
    if (!tokens.access && !tokens.refresh) {
      setIsLoading(false)
    } else {
      fetchProfile()
        .then((profile) => {
          if (active) {
            setUser(profile)
            setAuthError('')
          }
        })
        .catch((error) => {
          if (active) {
            if (error.response?.status === 401) {
              clearAuthTokens()
            } else {
              setAuthError(getApiErrorMessage(error))
            }
            setUser(null)
          }
        })
        .finally(() => {
          if (active) {
            setIsLoading(false)
          }
        })
    }

    return () => {
      active = false
      window.removeEventListener(AUTH_EXPIRED_EVENT, handleExpiredSession)
    }
  }, [])

  const login = useCallback(async (credentials) => {
    setAuthError('')
    clearAuthTokens()
    const tokens = await loginWithEmail(credentials)
    storeAuthTokens(tokens)

    try {
      const profile = await fetchProfile()
      setUser(profile)
      return profile
    } catch (error) {
      clearAuthTokens()
      setUser(null)
      throw error
    }
  }, [])

  const register = useCallback((details) => registerAccount(details), [])

  const logout = useCallback(async () => {
    const { refresh } = getAuthTokens()
    try {
      if (refresh) {
        await revokeRefreshToken(refresh)
      }
    } finally {
      clearAuthTokens()
      setUser(null)
      setAuthError('')
    }
  }, [])

  const value = useMemo(
    () => ({
      authError,
      isAuthenticated: Boolean(user),
      isLoading,
      login,
      logout,
      register,
      user,
    }),
    [authError, isLoading, login, logout, register, user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider.')
  }
  return context
}
