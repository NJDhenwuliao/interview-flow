<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { mockInterviewApi as api, type MockSession } from '@/services/mockInterviewApi'
import { useModelSettings } from '@/composables/useModelSettings'
const router=useRouter(), openSettings=useModelSettings()
const role=ref(''),company=ref(''),jd=ref(''),minutes=ref<15|30|45>(30),useBank=ref(true)
const interactionMode=ref<'text'|'voice'>('text')
const rows=ref<Pick<MockSession,'id'|'role'|'company'|'status'|'created_at'|'report_status'>[]>([]),cursor=ref<string|null>(null)
const busy=ref(false),error=ref(''),creating=ref(false)
let pending:{signature:string;key:string}|null=null
const labels:Record<string,string>={preparing:'正在准备',waiting_user:'进行中',generating:'进行中',paused:'已暂停',ended:'已结束',needs_attention:'需要处理',cancelled:'已取消'}
async function load(more=false){try{const result=await api.list(more?cursor.value||'':'');rows.value=more?[...rows.value,...result.items]:result.items;cursor.value=result.next_cursor}catch(e){error.value=e instanceof Error?e.message:'读取失败'}}
async function create(){if(busy.value)return;busy.value=true;error.value='';const body={role:role.value,company:company.value,jd:jd.value,minutes:minutes.value,use_bank:useBank.value,consent:true as const,interaction_mode:interactionMode.value};const signature=JSON.stringify(body);if(pending?.signature!==signature)pending={signature,key:crypto.randomUUID()};try{const s=await api.create(body,pending.key);pending=null;await router.push('/mock-interviews/'+s.id)}catch(e){error.value=e instanceof Error?e.message:'创建未确认，请重试；同一设置不会重复创建'}finally{busy.value=false}}
onMounted(()=>void load())
</script>
<template>
  <div class="mock-home"><header class="mock-hero"><div><span class="eyebrow">ADAPTIVE INTERVIEW</span><h1>模拟面试</h1><p>从你的经历出发，围绕目标岗位展开真正的问答与追问。</p></div><button class="button primary" @click="creating=!creating">{{creating?'收起设置':'开始新面试'}}</button></header>
    <p v-if="error" role="alert" class="error-text">{{error}}</p>
    <form v-if="creating||!rows.length" class="mock-create" @submit.prevent="create"><h2>准备一场技术综合面试</h2>
      <label>面试方式<select v-model="interactionMode"><option value="text">文字面试</option><option value="voice">实时语音 · 自然对话，可打断</option></select></label>
      <div class="mock-fields"><label>目标岗位<input v-model="role" required maxlength="200" placeholder="例如：Java 后端开发实习生" /></label><label>目标公司（可选）<input v-model="company" maxlength="200" placeholder="用于本场面试背景" /></label></div>
      <label>岗位要求 / JD（可选）<textarea v-model="jd" rows="5" maxlength="6000" placeholder="粘贴岗位要求，让面试更贴近实际目标" /></label>
      <div class="mock-fields"><label>面试时长<select v-model="minutes"><option :value="15">15分钟 · 快速练习</option><option :value="30">30分钟 · 综合面试</option><option :value="45">45分钟 · 深入交流</option></select></label><label class="mock-check"><input v-model="useBank" type="checkbox" />允许参考个人题库，AI也会自主出题</label></div>
      <p class="muted">自动使用已保存的个人背景、相关长期记忆和聊天模型。岗位、相关背景和本场问答会发送给所用供应商，可能产生费用；开启自动记忆时还会在后台整理新对话。面试中不公布分数，结束后统一复盘。</p>
      <div class="mock-buttons"><button class="button primary" :disabled="busy">{{busy?'正在创建…':'开始模拟面试'}}</button><button class="button secondary" type="button" @click="openSettings">模型设置</button></div>
    </form>
    <h2>我的面试</h2><div class="mock-history"><RouterLink v-for="s in rows" :key="s.id" :to="'/mock-interviews/'+s.id" class="mock-history-card"><div><strong>{{s.role}}</strong><p>{{s.company||'技术综合面试'}} · {{new Date(s.created_at).toLocaleString()}}</p></div><span class="tag">{{labels[s.status]||s.status}}</span></RouterLink></div>
    <button v-if="cursor" class="button secondary" @click="load(true)">加载更多</button>
  </div>
</template>
<style scoped>
.mock-home{max-width:1100px;margin:auto}.mock-hero{display:flex;justify-content:space-between;gap:20px;align-items:center;margin-bottom:28px}.mock-hero h1{font-size:32px;margin:8px 0}.mock-hero p{color:var(--muted);line-height:1.8}.mock-create{padding:28px;border:1px solid var(--line);border-radius:16px;background:white;display:grid;gap:20px;margin:24px 0 36px}.mock-create h2{margin:0}.mock-fields{display:grid;grid-template-columns:1fr 1fr;gap:22px}.mock-create label{display:grid;gap:9px;font-size:14px}.mock-create input,.mock-create textarea,.mock-create select{padding:12px;border:1px solid var(--line);border-radius:9px;font:inherit;width:100%}.mock-create .mock-check{display:flex;align-items:center}.mock-check input{width:auto}.mock-buttons{display:flex;gap:12px}.muted{font-size:13px;line-height:1.8}.mock-history{display:grid;gap:12px}.mock-history-card{display:flex;gap:20px;align-items:center;justify-content:space-between;padding:22px;border:1px solid var(--line);border-radius:13px;background:white;text-decoration:none;color:inherit}.mock-history-card:hover{border-color:var(--primary)}.mock-history-card p{font-size:13px;color:var(--muted);margin-bottom:0}@media(max-width:650px){.mock-hero{align-items:start;flex-direction:column}.mock-fields{grid-template-columns:1fr}.mock-create{padding:18px}}
</style>
