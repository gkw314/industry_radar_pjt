// Shared JSON transport. Callers choose authentication and retry policy.
export async function apiRequest(path, { method = 'GET', body, token, csrf, signal, keepalive = false } = {}) {
  if (!path.startsWith('/api/')) throw new Error('올바르지 않은 API 경로입니다.')
  const response = await fetch(path, {
    method, credentials: 'same-origin', signal, keepalive,
    headers: {
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(method !== 'GET' && csrf ? { 'X-CSRFToken': csrf } : {}),
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  })
  let data = null
  if (response.status !== 204) {
    try { data = await response.json() } catch { /* Proxy errors can return HTML. */ }
  }
  if (!response.ok || (response.status !== 204 && data === null)) {
    const error = new Error(data?.error?.message || '서버 응답을 확인하지 못했습니다. 다시 시도해 주세요.')
    error.status = response.status
    error.code = data?.error?.code || ''
    error.fields = data?.error?.fields || {}
    throw error
  }
  return data
}
