import { reactive, readonly } from 'vue'
import { apiRequest } from './api'

const state = reactive({ user: null, ready: false, error: '', session: null, expirationReason: '' })
export const auth = readonly(state)
let access = null
let csrf = null
let refreshing = null
let epoch = 0
const sessionErrors = new Set(['session_idle_expired', 'session_absolute_expired', 'session_invalid'])

function stateChanged() {
  const error = new Error('로그인 상태가 변경되었습니다. 다시 확인해 주세요.')
  error.code = 'auth_state_changed'
  return error
}

export function setSessionInfo(session) {
  if (!session) return
  if (state.session?.id === session.id
      && Date.parse(state.session.server_now) > Date.parse(session.server_now)) return
  state.session = { ...session, receivedAt: performance.now() }
}

export function clearAuth(reason = '') {
  ++epoch
  access = null
  state.user = null
  state.session = null
  state.error = ''
  state.expirationReason = reason
}

async function request(path, { method = 'GET', body, token } = {}) {
  return apiRequest(`/api/accounts/${path}/`, { method, body, token, csrf })
}

async function getCsrf() {
  const current = epoch
  const data = await request('csrf')
  if (current !== epoch) throw stateChanged()
  csrf = data.csrf_token
}

export async function signup(payload) {
  await getCsrf()
  return request('signup', { method: 'POST', body: payload })
}

export async function login(payload) {
  await getCsrf()
  const data = await request('login', { method: 'POST', body: payload })
  ++epoch
  access = data.access
  csrf = data.csrf_token
  state.user = data.user
  state.error = ''
  state.expirationReason = ''
  setSessionInfo(data.session)
}

async function refresh() {
  if (!refreshing) {
    const current = epoch
    const expectedSession = state.session?.id
    const run = async () => {
      await getCsrf()
      if (current !== epoch) throw stateChanged()
      const data = await request('token/refresh', { method: 'POST', body: {} })
      if (current !== epoch) throw stateChanged()
      if (expectedSession && data.session?.id !== expectedSession) {
        clearAuth('session_replaced')
        throw stateChanged()
      }
      access = data.access
      setSessionInfo(data.session)
    }
    // Cookies are shared across tabs. Serialize refresh rotation when Web Locks is available.
    const operation = globalThis.navigator?.locks
      ? navigator.locks.request('industry-radar-token-refresh', run) : run()
    const pending = operation.finally(() => { if (refreshing === pending) refreshing = null })
    refreshing = pending
  }
  return refreshing
}

export async function loadMe() {
  const current = epoch
  const data = await authenticatedRequest('/api/accounts/me/')
  if (current !== epoch) throw stateChanged()
  state.user = data.user
  setSessionInfo(data.session)
}

export async function restoreAuth() {
  state.ready = false
  state.error = ''
  try {
    await refresh()
    await loadMe()
  } catch (error) {
    if (error.code === 'auth_state_changed') return
    clearAuth(sessionErrors.has(error.code) ? error.code : '')
    if (error.status !== 401) state.error = '로그인 상태를 확인하지 못했습니다. 다시 시도해 주세요.'
  } finally {
    state.ready = true
  }
}

export async function logout() {
  const current = epoch
  const sessionId = state.session?.id
  await getCsrf()
  if (current !== epoch) throw stateChanged()
  await request('logout', { method: 'POST', body: sessionId ? { session_id: sessionId } : {} })
  if (current === epoch) clearAuth()
}

export async function expireSession(reason) {
  const sessionId = state.session?.id
  clearAuth(reason)
  // Server deadlines remain authoritative even if the network is unavailable.
  if (sessionId) {
    try {
      await getCsrf()
      await request('logout', { method: 'POST', body: { session_id: sessionId } })
    } catch { /* Local private state is already cleared; an expired session cannot be renewed. */ }
  }
}

export async function refreshSessionStatus(options = {}) {
  const current = epoch
  const data = await authenticatedRequest('/api/accounts/session/', options)
  if (current !== epoch) throw stateChanged()
  setSessionInfo(data.session)
  return data.session
}

export async function keepSession() {
  const current = epoch
  const data = await authenticatedRequest('/api/accounts/session/activity/', { method: 'POST', body: {}, keepalive: true })
  if (current !== epoch) throw stateChanged()
  setSessionInfo(data.session)
  return data.session
}

export async function accountRequest(path, options = {}) {
  return authenticatedRequest(`/api/accounts/${path}/`, options)
}

export async function authenticatedRequest(path, options = {}) {
  const current = epoch
  try {
    const data = await apiRequest(path, { ...options, token: access, csrf })
    if (current !== epoch) throw stateChanged()
    return data
  } catch (error) {
    if (current !== epoch) throw stateChanged()
    if (error.status !== 401) throw error
    if (sessionErrors.has(error.code)) {
      clearAuth(error.code)
      throw error
    }
    try {
      await refresh()
      if (current !== epoch) throw stateChanged()
      const data = await apiRequest(path, { ...options, token: access, csrf })
      if (current !== epoch) throw stateChanged()
      return data
    } catch (retryError) {
      if (current === epoch && retryError.status === 401) {
        clearAuth(sessionErrors.has(retryError.code) ? retryError.code : '')
      }
      throw retryError
    }
  }
}

export async function updateNickname(nickname) {
  const current = epoch
  const data = await accountRequest('me', { method: 'PATCH', body: { nickname } })
  if (current !== epoch) throw stateChanged()
  state.user = data.user
}
