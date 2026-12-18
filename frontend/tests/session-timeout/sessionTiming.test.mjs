import { test } from 'node:test'
import assert from 'node:assert/strict'
import { sessionRemaining } from '../../src/utils/sessionTiming.js'

const start = Date.parse('2026-12-18T00:00:00Z')
const session = {
  server_now: new Date(start).toISOString(), receivedAt: 100,
  idle_expires_at: new Date(start + 1800000).toISOString(),
  absolute_expires_at: new Date(start + 28800000).toISOString(),
}

test('warning begins with 60 seconds left, and idle ends at 30 minutes', () => {
  assert.equal(sessionRemaining(session, 100 + 29 * 60000).idle, 60000)
  assert.equal(sessionRemaining(session, 100 + 30 * 60000).idle, 0)
})

test('renewed idle cannot extend the eight hour deadline', () => {
  const renewed = { ...session, idle_expires_at: new Date(start + 9 * 3600000).toISOString() }
  assert.equal(sessionRemaining(renewed, 100 + 8 * 3600000).absolute, 0)
  assert.ok(sessionRemaining(renewed, 100 + 8 * 3600000).idle > 0)
})

test('server offset and elapsed monotonic time drive expiration', () => {
  assert.equal(sessionRemaining(session, 1100).idle, 1799000)
  assert.equal(sessionRemaining(null).absolute, Infinity)
})
