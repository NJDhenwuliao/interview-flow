<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import AppDialog from '@/components/AppDialog.vue'
import AnswerPanel from '@/components/AnswerPanel.vue'
import AssistantPanel from '@/components/AssistantPanel.vue'
import { useAppStore } from '@/stores/app'
import { defaultFilters, explore } from '@/services/explore'
import { topics } from '@/data/fixtures'
import type { Filters, Question } from '@/types/domain'
const store = useAppStore()
const route = useRoute()
const router = useRouter()
const filters = reactive<Filters>(defaultFilters())
const tab = ref('questions')
const page = ref(1)
const more = ref(false)
const expanded = ref<string[]>([])
const assistant = ref<{ question: Question; selection: string } | null>(null)
const pageSize = 6
function readQuery() {
  const defaults = defaultFilters()
  for (const key of Object.keys(defaults) as (keyof Filters)[]) {
    if (key === 'favorite') filters.favorite = route.query.favorite === 'true'
    else
      filters[key] =
        typeof route.query[key] === 'string' ? (route.query[key] as string) : defaults[key]
  }
  tab.value = route.query.tab === 'insights' ? 'insights' : 'questions'
  page.value = Math.max(1, Number(route.query.page) || 1)
}
readQuery()
watch(() => route.query, readQuery)
function sync() {
  const query: Record<string, string> = {}
  Object.entries(filters).forEach(([k, v]) => {
    if (v && v !== 'frequency') query[k] = String(v)
  })
  if (tab.value === 'insights') query.tab = tab.value
  if (page.value > 1) query.page = String(page.value)
  void router.replace({ query })
}
watch(
  filters,
  () => {
    page.value = 1
    sync()
  },
  { deep: true },
)
const result = computed(() => explore(store.data, filters))
const pages = computed(() => Math.max(1, Math.ceil(result.value.rows.length / pageSize)))
const currentPage = computed(() => Math.min(page.value, pages.value))
const rows = computed(() =>
  result.value.rows.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize),
)
const allCompanies = computed(() =>
  [...new Set(store.data.sources.map((s) => s.company))].filter(Boolean),
)
const topicCounts = computed(() =>
  topics.map((topic) => ({
    topic,
    count: result.value.sources.filter((s) =>
      s.questionIds.some((id) => store.data.questions.find((q) => q.id === id)?.topic === topic),
    ).length,
  })),
)
const filterCount = computed(
  () =>
    [filters.role, filters.experience, filters.internship, filters.from, filters.to].filter(Boolean)
      .length,
)
function toggle(id: string) {
  expanded.value = expanded.value.includes(id)
    ? expanded.value.filter((x) => x !== id)
    : [...expanded.value, id]
}
function ask(question: Question, selection: string) {
  assistant.value = { question, selection }
}
function switchTab(value: string) {
  tab.value = value
  sync()
}
function goPage(value: number) {
  page.value = value
  sync()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}
</script>

<template>
  <div :class="['page explore-page', { 'with-assistant': assistant }]">
    <div class="explore-content">
      <div class="page-title">
        <div>
          <div class="eyebrow">EXPLORE & LEARN</div>
          <h1>题库学习</h1>
          <p>从真实语境出发，理解原理，也练习表达。</p>
        </div>
        <span class="scope-label"><AppIcon name="ShieldCheck" :size="14" />来源可追溯</span>
      </div>
      <section class="explore-toolbar">
        <div class="scope-summary">
          <span class="scope-icon"><AppIcon name="Layers" :size="20" /></span>
          <div>
            <div>
              当前探索范围 <strong>{{ result.sources.length }}</strong> 场面试<span class="divider"
                >/</span
              ><strong>{{ result.companyCount }}</strong> 家公司<span class="divider">/</span
              ><strong>{{ result.rows.length }}</strong> 道题
            </div>
            <small
              >Agent 开发工程师 · 演示资料<span class="divider">·</span
              ><span class="text-primary">收藏 {{ store.favoriteCount }}</span
              ><span class="divider">·</span>待复习 {{ store.reviewCount }}</small
            >
          </div>
          <span class="sample-badge"><span class="status-dot" />本机演示数据</span>
        </div>
        <div class="explore-tabs">
          <div role="tablist" aria-label="探索视图">
            <button
              :class="{ active: tab === 'questions' }"
              role="tab"
              :aria-selected="tab === 'questions'"
              @click="switchTab('questions')"
            >
              <AppIcon name="BookOpen" :size="16" />题库学习<span>{{
                result.rows.length
              }}</span></button
            ><button
              :class="{ active: tab === 'insights' }"
              role="tab"
              :aria-selected="tab === 'insights'"
              @click="switchTab('insights')"
            >
              <AppIcon name="ChartNoAxesCombined" :size="16" />面经分析
            </button>
          </div>
          <button
            class="view-favorite"
            :class="{ active: filters.favorite }"
            :aria-pressed="filters.favorite"
            @click="filters.favorite = !filters.favorite"
          >
            <AppIcon name="Bookmark" :size="14" />只看收藏
          </button>
        </div>
        <div class="filter-line">
          <label class="search-input"
            ><AppIcon name="Search" :size="16" /><input
              v-model="filters.search"
              placeholder="搜索技术问题、知识点或关键词…"
              aria-label="搜索题目" /><button
              v-if="filters.search"
              class="icon-button"
              aria-label="清空搜索"
              @click="filters.search = ''"
            >
              <AppIcon name="X" :size="13" /></button></label
          ><select v-model="filters.company" aria-label="筛选公司">
            <option value="">全部公司</option>
            <option v-for="company in allCompanies" :key="company">{{ company }}</option></select
          ><select v-model="filters.difficulty" aria-label="筛选难度">
            <option value="">全部难度</option>
            <option>中等</option>
            <option>较难</option></select
          ><button class="button secondary filter-more" @click="more = true">
            <AppIcon name="Filter" :size="14" />筛选<span v-if="filterCount">{{
              filterCount
            }}</span>
          </button>
        </div>
        <div class="topic-line">
          <div class="topic-tabs">
            <button :class="{ active: !filters.topic }" @click="filters.topic = ''">全部</button
            ><button
              v-for="item in topicCounts"
              :key="item.topic"
              :class="{ active: filters.topic === item.topic }"
              @click="filters.topic = item.topic"
            >
              {{ item.topic }}<small>{{ item.count }}</small>
            </button>
          </div>
          <label class="sort-control"
            ><AppIcon name="ArrowDownWideNarrow" :size="14" /><select
              v-model="filters.sort"
              aria-label="排序方式"
            >
              <option value="frequency">样本频次</option>
              <option value="id">题目编号</option>
            </select></label
          >
        </div>
      </section>

      <template v-if="tab === 'questions'">
        <div class="list-caption">
          <span
            >{{ filters.topic || '全部知识点' }}<span class="divider">/</span
            >{{ result.rows.length }} 道题目</span
          ><span>按样本整理，持续积累</span>
        </div>
        <div v-if="!rows.length" class="empty-state">
          <AppIcon name="Search" :size="32" />
          <h2>没有找到匹配的题目</h2>
          <p>当前筛选范围内暂无可用记录。</p>
          <button class="button secondary" @click="Object.assign(filters, defaultFilters())">
            清除筛选
          </button>
        </div>
        <div class="question-list">
          <article
            v-for="row in rows"
            :key="row.question.id"
            class="question-card"
            :data-question="row.question.id"
          >
            <div class="question-topline">
              <div class="tag-row">
                <span class="question-id">{{ row.question.id }}</span
                ><span class="tag green">{{ row.question.topic }}</span
                ><span class="tag" :class="row.question.difficulty === '较难' ? 'red' : 'orange'">{{
                  row.question.difficulty
                }}</span
                ><span class="frequency"
                  ><AppIcon name="TrendingUp" :size="12" />{{ row.count }}/{{
                    result.sources.length
                  }}
                  场
                  <span>({{ ((row.count / result.sources.length) * 100).toFixed(1) }}%)</span></span
                >
              </div>
              <div class="question-personal">
                <span
                  v-if="store.study(row.question.id).mastery !== '未学习'"
                  class="tag"
                  :class="store.study(row.question.id).mastery === '基本掌握' ? 'green' : 'blue'"
                  >{{ store.study(row.question.id).mastery }}</span
                ><button
                  :class="['icon-button', { 'is-favorite': store.study(row.question.id).favorite }]"
                  :aria-label="`${store.study(row.question.id).favorite ? '取消收藏' : '收藏'} ${row.question.id}`"
                  :title="store.study(row.question.id).favorite ? '取消收藏' : '收藏题目'"
                  @click="store.toggleFavorite(row.question.id)"
                >
                  <AppIcon name="Star" :size="17" />
                </button>
              </div>
            </div>
            <RouterLink
              :to="{ path: `/explore/questions/${row.question.id}`, query: route.query }"
              class="question-title"
              >{{ row.question.title }}</RouterLink
            >
            <div class="question-meta">
              <span><AppIcon name="Link2" :size="12" />关联面经 {{ row.count }} 条</span
              ><span
                ><AppIcon name="Clock3" :size="12" />最近出现：{{ row.sources[0]?.company }} ·
                {{ row.sources[0]?.date }}</span
              ><span class="meta-tags">{{ row.question.tags.join(' / ') }}</span>
            </div>
            <div class="question-actions">
              <div>
                <button
                  class="answer-toggle"
                  :aria-expanded="expanded.includes(row.question.id)"
                  @click="toggle(row.question.id)"
                >
                  <AppIcon
                    :name="expanded.includes(row.question.id) ? 'ChevronUp' : 'ChevronDown'"
                    :size="14"
                  />{{
                    expanded.includes(row.question.id) ? '收起参考答案' : '展开参考答案'
                  }}</button
                ><button class="ask-action" @click="ask(row.question, row.question.title)">
                  <AppIcon name="MessageSquareText" :size="14" />选词提问
                </button>
              </div>
              <RouterLink
                :to="{ path: '/interviews/new', query: { question: row.question.id } }"
                class="practice-link"
                ><AppIcon name="Play" :size="13" />发起练习<AppIcon name="ArrowRight" :size="13"
              /></RouterLink>
            </div>
            <AnswerPanel
              v-if="expanded.includes(row.question.id)"
              :question="row.question"
              :sources="row.sources"
              compact
              @ask="(text) => ask(row.question, text)"
            />
          </article>
        </div>
        <div v-if="rows.length" class="pagination">
          <span
            >显示 {{ (currentPage - 1) * pageSize + 1 }}–{{
              Math.min(currentPage * pageSize, result.rows.length)
            }}
            / 共 {{ result.rows.length }} 道题</span
          >
          <div>
            <button
              class="icon-button"
              aria-label="上一页"
              :disabled="currentPage === 1"
              @click="goPage(currentPage - 1)"
            >
              <AppIcon name="ChevronLeft" :size="16" /></button
            ><button
              v-for="n in pages"
              :key="n"
              :class="['page-number', { active: currentPage === n }]"
              :aria-label="`第 ${n} 页`"
              :aria-current="currentPage === n ? 'page' : undefined"
              @click="goPage(n)"
            >
              {{ n }}</button
            ><button
              class="icon-button"
              aria-label="下一页"
              :disabled="currentPage === pages"
              @click="goPage(currentPage + 1)"
            >
              <AppIcon name="ChevronRight" :size="16" />
            </button>
          </div>
        </div>
      </template>
      <div v-else class="analytics">
        <div class="analytics-heading">
          <div>
            <span class="eyebrow">SAMPLE INSIGHTS</span>
            <h2>从样本中，找到准备的重点</h2>
          </div>
          <span class="tag">{{ result.sources.length }} 场有效样本</span>
        </div>
        <div class="analytics-grid">
          <section>
            <h3>知识主题覆盖</h3>
            <p class="muted text-small">同一场面试可涉及多个主题，比例不相加为 100%。</p>
            <button
              v-for="item in topicCounts"
              :key="item.topic"
              class="chart-row"
              @click="
                filters.topic = item.topic;
                switchTab('questions')
              "
            >
              <span>{{ item.topic }}</span>
              <div class="bar-track">
                <i
                  :style="{
                    width: result.sources.length
                      ? (item.count / result.sources.length) * 100 + '%'
                      : '0%',
                  }"
                />
              </div>
              <strong
                >{{ item.count }} <small>/ {{ result.sources.length }}</small></strong
              >
            </button>
          </section>
          <section>
            <h3>当前范围高频问题</h3>
            <RouterLink
              v-for="(row, i) in result.rows.slice(0, 5)"
              :key="row.question.id"
              :to="`/explore/questions/${row.question.id}`"
              class="ranking-row"
              ><span>{{ String(i + 1).padStart(2, '0') }}</span>
              <p>{{ row.question.title }}</p>
              <strong>{{ row.count }}<small>场</small></strong></RouterLink
            >
            <p v-if="!result.rows.length" class="muted">暂无匹配样本</p>
          </section>
        </div>
        <section class="insight-note">
          <AppIcon name="Sparkles" :size="23" />
          <div>
            <h3>当前样本观察</h3>
            <p v-if="result.rows[0]">
              在当前范围内，「{{ result.rows[0].question.title }}」关联
              {{ result.rows[0].count }} 场面试。准备时可围绕
              {{
                result.rows[0].question.points.slice(0, 3).join('、')
              }}
              展开，并结合项目中的真实取舍练习表达。
            </p>
            <p v-else>暂无足够数据形成观察。</p>
            <small>规则化演示摘要 · 非真实 AI 分析</small>
          </div>
        </section>
      </div>
      <footer class="page-disclaimer">
        <AppIcon
          name="CircleHelp"
          :size="12"
        />以上为虚构演示样本，不代表公司的真实出题概率。参考答案尚待独立核验。
      </footer>
    </div>
    <AssistantPanel
      v-if="assistant"
      :key="assistant.question.id"
      :question="assistant.question"
      :selection="assistant.selection"
      @close="assistant = null"
    />
    <AppDialog :open="more" title="筛选面经范围" @close="more = false"
      ><form @submit.prevent="more = false">
        <div class="form-grid">
          <label class="field"
            ><span>岗位</span
            ><select v-model="filters.role">
              <option value="">全部岗位</option>
              <option>Agent 开发工程师</option>
              <option>后端开发工程师</option>
            </select></label
          ><label class="field"
            ><span>岗位要求经验</span
            ><select v-model="filters.experience">
              <option value="">不限</option>
              <option>1-3 年</option>
              <option>3-5 年</option>
              <option>5 年以上</option>
            </select></label
          ><label class="field"
            ><span>实习属性</span
            ><select v-model="filters.internship">
              <option value="">全部</option>
              <option value="yes">实习</option>
              <option value="no">非实习</option>
              <option value="unknown">未知</option>
            </select></label
          ><label class="field"
            ><span>面试日期起</span
            ><input v-model="filters.from" type="date" :max="filters.to || undefined" /></label
          ><label class="field"
            ><span>面试日期止</span
            ><input v-model="filters.to" type="date" :min="filters.from || undefined"
          /></label>
        </div>
        <div class="form-actions">
          <button
            type="button"
            class="button secondary"
            @click="Object.assign(filters, defaultFilters())"
          >
            重置</button
          ><button type="submit" class="button primary">
            查看 {{ result.rows.length }} 道题目
          </button>
        </div>
      </form></AppDialog
    >
  </div>
</template>
