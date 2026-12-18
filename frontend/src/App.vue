<script setup>
import { auth, restoreAuth } from './auth'
import AppHeader from './components/AppHeader.vue'
import AuthPage from './views/AuthPage.vue'
import CompanyDetailPage from './views/CompanyDetailPage.vue'
import CompanySearchPage from './views/CompanySearchPage.vue'
import CommunityPage from './views/CommunityPage.vue'
import HomePage from './views/HomePage.vue'
import MyPage from './views/MyPage.vue'
import SessionGuard from './components/SessionGuard.vue'

const path = window.location.pathname.replace(/\/$/, '')
const authPage = path === '/login' || path === '/signup'
const companyId = path.match(/^\/companies\/(\d+)$/)?.[1]
const postId = path.match(/^\/insights\/(\d+)(?:\/edit)?$/)?.[1]
const authReady = restoreAuth()
</script>

<template>
  <AppHeader :is-authenticated="!!auth.user" />
  <SessionGuard />
  <p v-if="auth.error" role="alert">{{ auth.error }} <button @click="restoreAuth">다시 확인</button></p>
  <main id="main-content">
    <AuthPage v-if="authPage" :signup="path === '/signup'" />
    <HomePage v-else-if="path === ''" />
    <CompanySearchPage v-else-if="path === '/companies'" />
    <CompanyDetailPage v-else-if="companyId" :company-id="Number(companyId)" />
    <MyPage v-else-if="path === '/mypage'" />
    <CommunityPage v-else-if="path === '/insights' || path === '/insights/new' || postId"
      :post-id="postId ? Number(postId) : undefined"
      :writing="path === '/insights/new'"
      :editing="path.endsWith('/edit')"
      :auth-ready="authReady"
    />
  </main>
</template>

<style>
:root {
  --header-navy: #0b1f46;
  --header-height: 64px;
  font-family: Inter, 'Noto Sans KR', 'Malgun Gothic', sans-serif;
  color: #142846;
  background: #f4f7fb;
}

body {
  margin: 0;
}

@media (max-width: 560px) {
  :root { --header-height: 88px; }
}
</style>
