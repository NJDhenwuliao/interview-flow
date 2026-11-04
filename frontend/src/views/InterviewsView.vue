<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { RouterLink, onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import AppDialog from '@/components/AppDialog.vue'
import { useAppStore } from '@/stores/app'
import { api } from '@/services/api'
import { companies } from '@/data/fixtures'
const store = useAppStore()
const route = useRoute()
const router = useRouter()
const form = reactive({
  role: 'Agent 开发工程师',
  company: '',
  experience: '1-3 年',
  limit: 6,
  minutes: 30,
})
const busy = ref(false)
const error = ref('')
const answer = ref('')
const endOpen = ref(false)
const session = computed(() => store.data.sessions.find((s) => s.id === route.params.id))
const currentQuestion = computed(() =>
  store.data.questions.find((q) => q.id === session.value?.questionIds[session.value.turns.length]),
)
const isNew = computed(() => ['/training/new', '/interviews/new'].includes(route.path) || route.params.id === 'new')
const selectedId = computed(() =>
  typeof route.query.question === 'string' ? route.query.question : '',
)
const selectedQuestion = computed(() => store.data.questions.find((q) => q.id === selectedId.value))
const availableIds = computed(() => {
  const related = store.data.sources.filter(
    (s) =>
      s.status === '已入库' &&
      (!form.company || s.company === form.company) &&
      s.role === form.role &&
      (!form.experience || s.experience === form.experience),
  )
  const ids = store.data.questions
    .filter((q) => related.some((s) => s.questionIds.includes(q.id)))
    .map((q) => q.id)
  return selectedId.value ? ids.filter((id) => id === selectedId.value) : ids
})
let pendingTurnId = ''
async function create() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const s = await api.createInterview({
      ...form,
      limit: Number(form.limit),
      minutes: Number(form.minutes),
      questionIds: availableIds.value,
    })
    await store.refresh()
    await router.push(`/training/${s.id}`)
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
async function submit() {
  if (!session.value || !currentQuestion.value || !answer.value.trim() || busy.value) return
  busy.value = true
  error.value = ''
  pendingTurnId ||= crypto.randomUUID()
  try {
    await api.submitAnswer(session.value.id, currentQuestion.value.id, answer.value, pendingTurnId)
    answer.value = ''
    pendingTurnId = ''
    await store.refresh()
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
async function finish() {
  if (!session.value || busy.value) return
  busy.value = true
  try {
    await api.finishInterview(session.value.id)
    answer.value = ''
    endOpen.value = false
    await store.refresh()
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
function guard(event: BeforeUnloadEvent) {
  if (answer.value.trim()) event.preventDefault()
}
window.addEventListener('beforeunload', guard)
onBeforeUnmount(() => window.removeEventListener('beforeunload', guard))
onBeforeRouteLeave(() => !answer.value.trim() || window.confirm('当前回答尚未提交，确定离开？'))
watch(
  () => route.params.id,
  () => {
    answer.value = ''
    error.value = ''
    pendingTurnId = ''
  },
)
</script>
<template>
  <div class="page interview-page">
    <template v-if="isNew"
      ><div class="page-title">
        <div>
          <div class="eyebrow">PRACTICE WITH PURPOSE</div>
          <h1>开始一场有目标的训练</h1>
          <p>选定方向，在真实作答中发现还没有讲清楚的地方。</p>
        </div>
        <RouterLink to="/training" class="button secondary">训练记录</RouterLink>
      </div>
      <div class="interview-setup">
        <form @submit.prevent="create">
          <h2>训练目标</h2>
          <div class="form-grid">
            <label class="field"
              ><span>目标岗位</span
              ><select v-model="form.role">
                <option>Agent 开发工程师</option>
                <option>后端开发工程师</option>
              </select></label
            ><label class="field"
              ><span>目标公司</span
              ><select v-model="form.company">
                <option value="">不限公司</option>
                <option v-for="c in companies" :key="c">{{ c }}</option>
              </select></label
            ><label class="field"
              ><span>岗位要求经验</span
              ><select v-model="form.experience">
                <option value="">不限</option>
                <option>1-3 年</option>
                <option>3-5 年</option>
              </select></label
            ><label class="field"
              ><span>主问题上限</span
              ><input v-model.number="form.limit" type="number" min="1" max="12" required /></label
            ><label class="field"
              ><span>目标时长（分钟）</span
              ><input v-model.number="form.minutes" type="number" min="5" max="90" required /><small
                >本轮演示不自动计时结束。</small
              ></label
            >
          </div>
          <div v-if="selectedQuestion" class="info-strip">
            <AppIcon name="BookOpen" />专项练习：{{ selectedQuestion.title }}
          </div>
          <p v-if="error" class="error-text">{{ error }}</p>
          <div class="form-actions">
            <button type="submit" class="button primary" :disabled="busy || !availableIds.length">
              <AppIcon
                :name="busy ? 'LoaderCircle' : 'Play'"
                :class="{ spin: busy }"
                :size="15"
              />{{ busy ? '创建中' : '开始演示训练' }}
            </button>
          </div>
        </form>
        <aside class="setup-summary">
          <span class="eyebrow">SESSION PREVIEW</span>
          <h2>这一次，专注表达</h2>
          <dl>
            <div>
              <dt>岗位方向</dt>
              <dd>{{ form.role }}</dd>
            </div>
            <div>
              <dt>公司范围</dt>
              <dd>{{ form.company || '不限公司' }}</dd>
            </div>
            <div>
              <dt>候选题目</dt>
              <dd>{{ availableIds.length }} 道</dd>
            </div>
            <div>
              <dt>本轮问题</dt>
              <dd>最多 {{ Math.min(form.limit, availableIds.length) }} 道</dd>
            </div>
            <div>
              <dt>模型状态</dt>
              <dd>未连接 · 预设演示</dd>
            </div>
          </dl>
          <p>本轮使用题库中的预设问题，保存你的回答。动态追问与 AI 评分尚未接入。</p>
          <p v-if="!availableIds.length" class="error-text">当前目标没有匹配题目，请调整范围。</p>
        </aside>
      </div></template
    >
    <template v-else-if="session && session.status === '进行中'"
      ><div class="session-header">
        <div>
          <span class="eyebrow">TRAINING IN PROGRESS</span>
          <h1>{{ session.role }}</h1>
          <p>
            {{ session.company || '不限公司' }} · {{ session.experience || '经验不限' }} · 预设演示
          </p>
        </div>
        <button class="button secondary" @click="endOpen = true">结束训练</button>
      </div>
      <div class="session-progress">
        <span>问题 {{ session.turns.length + 1 }} / {{ session.questionIds.length }}</span>
        <div class="bar-track">
          <i :style="{ width: (session.turns.length / session.questionIds.length) * 100 + '%' }" />
        </div>
        <span>{{ session.turns.length }} 条回答已保存至本机</span>
      </div>
      <div class="interview-room">
        <div class="interview-dialogue">
          <div v-for="turn in session.turns" :key="turn.id" class="past-turn">
            <div class="interviewer-label">
              <AppIcon name="UsersRound" :size="15" />训练助手 · 演示
            </div>
            <h3>{{ turn.prompt }}</h3>
            <p>{{ turn.answer }}</p>
          </div>
          <section v-if="currentQuestion" class="current-prompt">
            <div class="interviewer-label">
              <AppIcon name="UsersRound" :size="17" />训练助手 · 演示<span>{{
                currentQuestion.topic
              }}</span>
            </div>
            <h2>{{ currentQuestion.title }}</h2>
            <span class="muted text-small"
              >{{ currentQuestion.difficulty }} · {{ currentQuestion.id }}</span
            >
          </section>
          <form class="interview-compose" @submit.prevent="submit">
            <label for="interview-answer">你的回答</label
            ><textarea
              id="interview-answer"
              v-model="answer"
              rows="8"
              maxlength="15000"
              placeholder="从你的理解与项目实践出发…"
            />
            <div>
              <span class="muted text-small">{{ answer.length }} 字 · 未提交草稿不会持久保存</span
              ><button class="button primary" :disabled="busy || !answer.trim()" type="submit">
                <AppIcon
                  :name="busy ? 'LoaderCircle' : 'Send'"
                  :class="{ spin: busy }"
                  :size="15"
                />{{ busy ? '提交中' : '提交回答' }}
              </button>
            </div>
            <p v-if="error" class="error-text">{{ error }}</p>
          </form>
        </div>
        <aside class="interview-side">
          <h3>本轮进度</h3>
          <div
            v-for="(id, i) in session.questionIds"
            :key="id"
            :class="[
              'progress-step',
              { complete: i < session.turns.length, current: i === session.turns.length },
            ]"
          >
            <span
              ><AppIcon v-if="i < session.turns.length" name="Check" :size="13" /><template
                v-else
                >{{ i + 1 }}</template
              ></span
            >
            <div>
              {{ store.data.questions.find((q) => q.id === id)?.topic
              }}<small>{{
                i < session.turns.length
                  ? '已回答'
                  : i === session.turns.length
                    ? '进行中'
                    : '待开始'
              }}</small>
            </div>
          </div>
        </aside>
      </div>
      <AppDialog :open="endOpen" title="结束本次训练？" @close="endOpen = false"
        ><p>
          已提交的
          {{ session.turns.length }} 条回答会保留。未提交的草稿将舍弃，结束后可以查看问答复盘。
        </p>
        <div class="form-actions">
          <button class="button secondary" :disabled="busy" @click="endOpen = false">
            继续训练</button
          ><button class="button primary" :disabled="busy" @click="finish">确认结束</button>
        </div></AppDialog
      ></template
    >
    <template v-else-if="session"
      ><div class="page-title">
        <div>
          <div class="eyebrow">SESSION REVIEW</div>
          <h1>每一次回答，都是下一步的线索</h1>
          <p>
            {{ session.role }} · {{ session.company || '不限公司' }} ·
            {{ session.createdAt.slice(0, 10) }}
          </p>
        </div>
        <RouterLink to="/training/new" class="button primary"
          >再次练习<AppIcon name="Play" :size="14"
        /></RouterLink>
      </div>
      <div class="report-summary">
        <div>
          <strong>{{ session.turns.length }}</strong
          ><span>已回答问题</span>
        </div>
        <div>
          <strong>{{
            new Set(
              session.turns.map(
                (t) => store.data.questions.find((q) => q.id === t.questionId)?.topic,
              ),
            ).size
          }}</strong
          ><span>涉及知识主题</span>
        </div>
        <div>
          <span class="tag orange">AI 评分未接入</span>
          <p>保留回答原文，不生成虚构分数。</p>
        </div>
      </div>
      <div class="section-title">
        <h2>逐题回顾</h2>
        <RouterLink to="/training">返回训练记录</RouterLink>
      </div>
      <article v-for="(turn, i) in session.turns" :key="turn.id" class="report-turn">
        <span class="eyebrow">QUESTION {{ String(i + 1).padStart(2, '0') }}</span>
        <h3>{{ turn.prompt }}</h3>
        <h4>我的回答</h4>
        <p class="source-original">{{ turn.answer }}</p>
        <details>
          <summary>查看参考要点</summary>
          <p>{{ store.data.questions.find((q) => q.id === turn.questionId)?.summary }}</p>
        </details>
        <div class="form-actions">
          <button
            class="button secondary"
            @click="
              store
                .updateStudy(turn.questionId, { mastery: '待复习' })
                .then(() => store.notify('已加入待复习'))
                .catch((e) => store.notify(String(e)))
            "
          >
            加入复习</button
          ><RouterLink :to="`/explore/questions/${turn.questionId}`" class="button subtle"
            >深入学习<AppIcon name="ArrowRight" :size="14"
          /></RouterLink>
        </div>
      </article>
      <div v-if="!session.turns.length" class="empty-state">
        <h2>还没有有效回答</h2>
        <p>本次训练已结束，没有可供复盘的作答记录。</p>
      </div></template
    >
    <template v-else-if="route.params.id"
      ><div class="empty-state">
        <h2>训练记录不存在</h2>
        <RouterLink to="/training" class="button primary">返回训练记录</RouterLink>
      </div></template
    >
    <template v-else
      ><div class="page-title">
        <div>
          <div class="eyebrow">QUESTION BANK TRAINING</div>
          <h1>在练习中，把想法讲清楚</h1>
          <p>围绕目标岗位作答，保留每一次思考与表达。</p>
        </div>
        <RouterLink to="/training/new" class="button primary"
          ><AppIcon name="Plus" :size="15" />新建训练</RouterLink
        >
      </div>
      <div v-if="!store.data.sessions.length" class="interview-intro">
        <div class="intro-symbol"><AppIcon name="UsersRound" :size="36" /></div>
        <h2>你的第一场题库训练</h2>
        <p>从一道熟悉的问题开始，到可以清晰讲出工程取舍。</p>
        <RouterLink to="/training/new" class="button primary"
          >开始演示训练<AppIcon name="ArrowRight" :size="15" /></RouterLink
        ><small>预设题目 · 本机保存 · 无真实 AI 评分</small>
      </div>
      <div v-else class="session-list">
        <RouterLink
          v-for="s in store.data.sessions"
          :key="s.id"
          :to="`/training/${s.id}`"
          class="session-list-row"
          ><span class="task-icon"><AppIcon name="UsersRound" /></span>
          <div>
            <h3>{{ s.role }}</h3>
            <p>
              {{ s.company || '不限公司' }} · {{ s.createdAt.slice(0, 10) }} ·
              {{ s.turns.length }} 条回答
            </p>
          </div>
          <span class="tag" :class="s.status === '进行中' ? 'green' : ''">{{ s.status }}</span
          ><span class="session-list-action"
            >{{ s.status === '进行中' ? '继续训练' : '查看复盘'
            }}<AppIcon name="ArrowRight" :size="15" /></span
        ></RouterLink></div
    ></template>
  </div>
</template>
