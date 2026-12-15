import axios from 'axios'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '/api',
  timeout: 20000,
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('eduprocure_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401 && !window.location.pathname.includes('/login')) {
      localStorage.removeItem('eduprocure_token')
      localStorage.removeItem('eduprocure_user')
      window.location.href = '/login'
    }
    return Promise.reject(err)
  }
)

export const formatCurrency = (val) => {
  const num = Number(val || 0)
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(num)
}

export const extractError = (err) => {
  return err?.response?.data?.message || err?.response?.data?.detail || err?.message || 'Operation failed'
}

export default api
