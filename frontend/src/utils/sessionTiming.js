export function sessionRemaining(session, now = performance.now()) {
  if (!session) return { idle: Infinity, absolute: Infinity }
  const elapsed = Math.max(0, now - session.receivedAt)
  const serverNow = Date.parse(session.server_now)
  return {
    idle: Date.parse(session.idle_expires_at) - serverNow - elapsed,
    absolute: Date.parse(session.absolute_expires_at) - serverNow - elapsed,
  }
}
