import React, { createContext, useContext, useEffect, useState } from 'react'
import api from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    try {
      const raw = localStorage.getItem('eduprocure_user')
      return raw ? JSON.parse(raw) : null
    } catch {
      return null
    }
  })
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const token = localStorage.getItem('eduprocure_token')
    if (!token) {
      setLoading(false)
      return
    }
    api
      .get('/auth/me')
      .then((res) => {
        setUser(res.data)
        localStorage.setItem('eduprocure_user', JSON.stringify(res.data))
      })
      .catch(() => {
        localStorage.removeItem('eduprocure_token')
        localStorage.removeItem('eduprocure_user')
        setUser(null)
      })
      .finally(() => setLoading(false))
  }, [])

  const login = async (email, password) => {
    const res = await api.post('/auth/login', { email, password })
    localStorage.setItem('eduprocure_token', res.data.access_token)
    localStorage.setItem('eduprocure_user', JSON.stringify(res.data.user))
    setUser(res.data.user)
    return res.data.user
  }

  const logout = () => {
    localStorage.removeItem('eduprocure_token')
    localStorage.removeItem('eduprocure_user')
    setUser(null)
  }

  const hasRole = (...roles) => {
    if (!user) return false
    const userRoles = user.roles || [user.role]
    return roles.some((r) => userRoles.includes(r))
  }

  const hasModule = (moduleKey) => {
    if (!user) return false
    const mods = user.allowed_modules || []
    return mods.includes(moduleKey) || user.role === 'System Administrator'
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, logout, hasRole, hasModule }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
