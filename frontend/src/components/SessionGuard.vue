<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { auth, clearAuth, expireSession, keepSession, logout, refreshSessionStatus, setSessionInfo } from '../auth'
import { sessionRemaining } from '../utils/sessionTiming'

const remaining = ref({ idle: Infinity, absolute: Infinity })
const busy = ref(false)
const error = ref('')
const warningDialog = ref(null)
const warning = computed(() => auth.user && auth.session
  && Math.min(remaining.value.idle, remaining.value.absolute) <= auth.session.warning_seconds * 1000)
const absoluteWarning = computed(() => remaining.value.absolute <= remaining.value.idle)
const seconds = computed(() => Math.max(0, Math.ceil(Math.min(remaining.value.idle, remaining.value.absolute) / 1000)))
const loginHref = computed(() => `/login?next=${encodeURIComponent(location.pathname + location.search)}`)
const notices = {
  session_idle_expired: '30분 동안 활동이 없어 로그아웃되었어요.',
  session_absolute_expired: '로그인 후 8시간이 지나 로그아웃되었어요.',
  session_invalid: '로그인이 종료되었어요. 다시 로그인해 주세요.',
  session_replaced: '다른 탭에서 로그인 상태가 변경되었어요. 다시 확인해 주세요.',
}
let interval, activityTimer, channel
let lastSent = -Infinity
let syncing = false
let checkingExpiry = false
let expiryController
let disposed = false
const activityEvents = ['pointerdown', 'keydown', 'wheel', 'touchstart']

function publish(type) {
  if (!auth.session) return
  const { receivedAt, ...session } = auth.session
  channel?.postMessage({ type, session })
}

function tick() {
  remaining.value = sessionRemaining(auth.session)
  if (auth.user && auth.session && Math.min(remaining.value.idle, remaining.value.absolute) <= 0) {
    if (remaining.value.absolute <= 0) expireSession('session_absolute_expired')
    else verifyIdleExpiration()
  }
}

async function verifyIdleExpiration() {
  if (checkingExpiry) return
  checkingExpiry = true
  const id = auth.session?.id
  expiryController = new AbortController()
  const timeout = window.setTimeout(() => expiryController?.abort(), 2000)
  try {
    await refreshSessionStatus({ signal: expiryController.signal })
    if (auth.session?.id === id) remaining.value = sessionRemaining(auth.session)
  } catch {
    if (!disposed && auth.session?.id === id) expireSession('session_idle_expired')
  } finally { window.clearTimeout(timeout); checkingExpiry = false }
}

async function sendActivity() {
  window.clearTimeout(activityTimer)
  activityTimer = null
  if (!auth.user || !auth.session || warning.value || syncing) return
  syncing = true
  lastSent = performance.now()
  try { await keepSession(); publish('activity'); tick() } catch { /* Warning/expiry still runs if offline. */ }
  finally { syncing = false }
}

function activity(event) {
  if (!event.isTrusted || !auth.user || !auth.session || warning.value || document.hidden) return
  // Only real interaction schedules a heartbeat; polling and refresh never renew idle time.
  const wait = Math.max(0, 30000 - (performance.now() - lastSent))
  if (!wait) sendActivity()
  else if (activityTimer == null) activityTimer = window.setTimeout(sendActivity, wait)
}

async function maintain() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await keepSession(); publish('activity'); tick() }
  catch (failure) { error.value = failure.message || '연결을 확인한 뒤 다시 시도해 주세요.' }
  finally { busy.value = false }
}

async function signOut() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await logout() } catch (failure) { error.value = failure.message }
  finally { busy.value = false }
}

async function visible() {
  if (document.hidden || !auth.user || !auth.session) return
  // An active sibling tab may have renewed the same session while this tab was asleep.
  try { await refreshSessionStatus() } catch { /* An expired response clears auth centrally. */ }
  tick()
}

watch(warning, (open) => {
  if (open && !warningDialog.value?.open) warningDialog.value?.showModal()
  else if (!open) warningDialog.value?.close()
}, { flush: 'post' })
watch(() => auth.session?.id, (id, previous) => {
  window.clearInterval(interval)
  window.clearTimeout(activityTimer)
  activityTimer = null
  error.value = ''
  lastSent = -Infinity
  if (id) { tick(); interval = window.setInterval(tick, 1000) }
  if (previous && !id) channel?.postMessage({ type: 'ended', id: previous, reason: auth.expirationReason })
  if (id && previous !== id) publish('changed')
}, { immediate: true })

onMounted(() => {
  for (const event of activityEvents) window.addEventListener(event, activity, { passive: true })
  document.addEventListener('visibilitychange', visible)
  if ('BroadcastChannel' in window) {
    channel = new BroadcastChannel('industry-radar-session')
    channel.onmessage = ({ data }) => {
      if (data.type === 'activity' && data.session?.id === auth.session?.id) {
        setSessionInfo(data.session); tick()
      } else if (data.type === 'ended' && data.id === auth.session?.id) {
        clearAuth(data.reason || '')
      } else if (data.type === 'changed' && auth.session && data.session?.id !== auth.session.id) {
        clearAuth('session_replaced')
      }
    }
  }
})
onBeforeUnmount(() => {
  disposed = true
  expiryController?.abort()
  window.clearInterval(interval)
  window.clearTimeout(activityTimer)
  for (const event of activityEvents) window.removeEventListener(event, activity)
  document.removeEventListener('visibilitychange', visible)
  channel?.close()
  channel = null
})
</script>

<template>
  <div v-if="auth.expirationReason" class="session-notice" role="status">
    <span>{{ notices[auth.expirationReason] || notices.session_invalid }}</span>
    <a :href="loginHref">다시 로그인</a>
  </div>
  <dialog ref="warningDialog" class="session-dialog" aria-labelledby="session-warning-title" @cancel.prevent>
    <span class="session-label">로그인 유지 안내</span>
    <h2 id="session-warning-title">{{ absoluteWarning ? '다시 로그인할 시간이 다가왔어요' : '로그인을 유지할까요?' }}</h2>
    <p>{{ absoluteWarning ? '보안을 위해 로그인 후 최대 8시간까지만 이용할 수 있어요.' : '잠시 활동이 없어 곧 자동 로그아웃될 예정이에요.' }}</p>
    <p class="remaining-time">{{ seconds }}초 후 로그아웃</p>
    <p class="session-help">작성 중인 내용이 있다면 만료 전에 저장해 주세요.</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="session-actions">
      <button type="button" class="secondary" :disabled="busy" @click="signOut">지금 로그아웃</button>
      <button v-if="!absoluteWarning" type="button" :disabled="busy" @click="maintain">{{ busy ? '확인 중…' : '로그인 유지' }}</button>
      <button v-else type="button" @click="warningDialog.close()">확인하고 계속하기</button>
    </div>
  </dialog>
</template>

<style scoped>
.session-notice { display: flex; justify-content: center; flex-wrap: wrap; gap: 12px; padding: 14px 20px; background: #edf4ff; color: #315d91; font-size: 14px; line-height: 1.7; }
.session-notice a { color: #234f86; font-weight: 700; }
.session-dialog { box-sizing: border-box; width: min(440px, calc(100% - 32px)); border: 1px solid #dce5f1; border-radius: 16px; padding: 28px; color: #142846; }
.session-dialog::backdrop { background: rgb(11 31 70 / 45%); }
.session-label { color: #6380a5; font-size: 12px; font-weight: 600; }
h2 { margin: 12px 0; font-size: 22px; line-height: 1.5; word-break: keep-all; }
p { color: #60718a; font-size: 14px; line-height: 1.8; }
.remaining-time { color: #315d91; font-weight: 700; }
.session-help { font-size: 12px; }
.session-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 10px; margin-top: 24px; }
button { min-height: 44px; padding: 10px 16px; border: 1px solid #163c6b; border-radius: 8px; background: #163c6b; color: white; font: inherit; font-size: 14px; cursor: pointer; }
button.secondary { border-color: #d3dfed; background: white; color: #456284; }
button:disabled { opacity: .5; cursor: wait; }
button:focus-visible, a:focus-visible { outline: 2px solid #759dcc; outline-offset: 3px; }
</style>
