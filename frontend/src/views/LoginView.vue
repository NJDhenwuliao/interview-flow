<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import { useAuthStore } from '@/stores/auth'
import { liveApi } from '@/services/liveApi'
import { sessionTabId } from '@/services/sessionEvents'
const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const registering = ref(false)
const name = ref('')
const email = ref('')
const password = ref('')
const confirmation = ref('')
const busy = ref(false)
const error = ref('')
function toggle() { registering.value = !registering.value; password.value = ''; confirmation.value = ''; error.value = '' }
async function submit() {
  if (busy.value) return
  error.value = ''
  if (registering.value && password.value !== confirmation.value) { error.value = '两次密码输入不一致'; return }
  busy.value = true
  try {
    const user = registering.value
      ? await liveApi.register(name.value, email.value, password.value)
      : await liveApi.login(email.value, password.value)
    auth.accept(user)
    if ('BroadcastChannel' in window) {
      const channel = new BroadcastChannel('interviewflow-session')
      channel.postMessage({ type: 'session-changed', sender: sessionTabId }); channel.close()
    }
    password.value = ''
    confirmation.value = ''
    const next = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    // Only internal supported routes; no protocol-relative or external redirect.
    await router.replace(/^\/(materials|workspace)(\?|$)/.test(next) ? next : '/materials')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '登录失败'
  } finally { busy.value = false }
}
</script>
<template>
  <main class="auth-page">
    <section class="auth-intro">
      <div class="brand"><span class="brand-mark"><AppIcon name="SquareTerminal" /></span><span>InterviewFlow<small>把每一次面试，变成下一次的准备。</small></span></div>
      <div><span class="eyebrow">YOUR PRIVATE INTERVIEW LIBRARY</span><h1>积累真实经历，<br />准备下一次机会。</h1><p>从一篇面经开始，保留原文、整理版本。<br />你的资料，只属于你的个人空间。</p><div class="auth-points"><span><AppIcon name="ShieldCheck" />个人资料隔离</span><span><AppIcon name="FileText" />正文版本留存</span></div></div>
      <small class="muted">整理面经、管理个人题库，使用学习助手和题库训练巩固理解。</small>
    </section>
    <section class="auth-card">
      <span class="eyebrow">{{ registering ? 'CREATE YOUR WORKSPACE' : 'WELCOME BACK' }}</span>
      <h2>{{ registering ? '创建个人空间' : '登录你的工作空间' }}</h2>
      <p class="muted">{{ registering ? '使用邮箱作为登录名，目前不提供邮件验证或密码找回。' : '继续整理你的面试经历。' }}</p>
      <p v-if="auth.connectionError" class="error-text" role="alert">{{ auth.connectionError }}</p>
      <form @submit.prevent="submit">
        <label v-if="registering" class="field"><span>昵称</span><input v-model="name" required maxlength="80" autocomplete="nickname" :disabled="busy" /></label>
        <label class="field"><span>邮箱</span><input v-model="email" type="email" required maxlength="254" autocomplete="username" placeholder="you@example.com" :disabled="busy" /></label>
        <label class="field"><span>密码{{ registering ? '（至少 12 个字符）' : '' }}</span><input v-model="password" type="password" required :minlength="registering ? 12 : 1" maxlength="256" :autocomplete="registering ? 'new-password' : 'current-password'" :disabled="busy" /></label>
        <label v-if="registering" class="field"><span>确认密码</span><input v-model="confirmation" type="password" required minlength="12" maxlength="256" autocomplete="new-password" :disabled="busy" /></label>
        <p v-if="error" class="error-text" role="alert">{{ error }}</p>
        <button class="button primary auth-submit" type="submit" :disabled="busy"><AppIcon v-if="busy" name="LoaderCircle" class="spin" />{{ busy ? '正在处理…' : registering ? '注册并进入' : '登录' }}</button>
      </form>
      <div class="auth-switch">{{ registering ? '已有账号？' : '第一次使用？' }}<button class="text-button" :disabled="busy" @click="toggle">{{ registering ? '返回登录' : '创建账号' }}</button></div>
      <p class="muted text-small">登录凭据由 HttpOnly Cookie 管理，不保存在浏览器本地存储中。</p>
    </section>
  </main>
</template>
<style scoped>
.auth-page { min-height: 100vh; display: grid; grid-template-columns: 1.1fr 1fr; gap: 60px; padding: clamp(28px,6vw,90px); align-items: center; background: radial-gradient(ellipse at 0 25%, #dfefe7, transparent 65%), #f5f7fa; }
.auth-intro { align-self: stretch; display: flex; flex-direction: column; justify-content: space-between; min-height: 560px; }
.auth-intro h1 { font-size: clamp(32px,3.3vw,48px); line-height: 1.5; color: #203e36; letter-spacing: -.03em; }
.auth-intro p { color: #627970; line-height: 2; }
.auth-points { display: flex; flex-wrap: wrap; gap: 22px; margin-top: 26px; color: #087f70; }
.auth-points span { display: flex; align-items: center; gap: 8px; }
.auth-card { background: white; border: 1px solid var(--line); border-radius: 18px; padding: clamp(24px,3vw,44px); max-width: 460px; width: 100%; box-shadow: 0 16px 70px #244a3510; }
.auth-card h2 { font-size: 25px; margin: 14px 0; }
.auth-card form { display: grid; gap: 18px; margin-top: 26px; }
.auth-submit { width: 100%; justify-content: center; min-height: 44px; }
.auth-switch { margin: 24px 0; text-align: center; }
.text-button { border: 0; background: none; color: var(--primary); padding: 6px; }
@media(max-width:800px) { .auth-page { display: flex; flex-direction: column; gap: 28px; padding: 24px; } .auth-intro { min-height: auto; } .auth-intro > div:nth-child(2), .auth-intro > small { display: none; } .auth-card { max-width: 500px; } }
</style>
