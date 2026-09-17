import { createFixtureData } from '@/data/fixtures'
import type { AppData, InterviewApi, InterviewSession, SourceDocument } from '@/types/domain'

import { isMock } from './mode'
export { isMock } from './mode'
const storageKey = 'interviewflow.demo.v1'
function readData(): AppData {
  const base = createFixtureData()
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (!saved || !Array.isArray(saved.sources) || !Array.isArray(saved.sessions) || !saved.study)
      return base
    if (
      !saved.sources.every(
        (s: SourceDocument) =>
          s &&
          typeof s.id === 'string' &&
          typeof s.text === 'string' &&
          Array.isArray(s.questionIds),
      )
    )
      return base
    if (
      !saved.sessions.every(
        (s: InterviewSession) =>
          s && typeof s.id === 'string' && Array.isArray(s.turns) && Array.isArray(s.questionIds),
      )
    )
      return base
    return {
      ...base,
      sources: saved.sources,
      study: saved.study,
      sessions: saved.sessions,
      model: saved.model || null,
    }
  } catch {
    return base
  }
}
function persist(data: AppData) {
  const { questions: _questions, ...saved } = data
  try {
    localStorage.setItem(storageKey, JSON.stringify(saved))
  } catch {
    throw new Error('本机存储不可用或空间不足，修改尚未保存。')
  }
}
function delay(ms = 200, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('已停止', 'AbortError'))
    const abort = () => {
      clearTimeout(timer)
      reject(new DOMException('已停止', 'AbortError'))
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', abort)
      resolve()
    }, ms)
    signal?.addEventListener('abort', abort, { once: true })
  })
}
const mockApi: InterviewApi = {
  async load(signal) {
    await delay(180, signal)
    return readData()
  },
  async updateStudy(id, record) {
    const data = readData()
    data.study[id] = record
    persist(data)
  },
  async ask(request, signal) {
    await delay(900, signal)
    const q = readData().questions.find((q) => q.id === request.questionId)
    if (!q) throw new Error('题目不存在，请重新选择。')
    if (/引用|忠实|faithfulness/i.test(`${request.selection} ${request.message}`))
      return '引用支持程度关注的是：回答中的论断，是否真的能从被引用的材料中得到支持。\n\n可以分三步核验：\n1. 将回答拆成独立、可核验的论断。\n2. 对每条论断定位引用片段，检查材料是否蕴含该结论，而不是仅有相同关键词。\n3. 对不支持或证据不足的论断标记并人工抽查；模型裁判只能作为辅助。\n\n面试中还可以补充：将“检索正确但回答无依据”的案例单独加入评测集，防止只优化 Recall@K。\n\n依据：本题演示参考答案 · 生成层评测。此回复为预设演示内容。'
    return `围绕「${q.title}」可以从以下几个角度展开：\n\n${q.summary}\n\n关键要点\n${q.points.map((p, i) => `${i + 1}. ${p}`).join('\n')}\n\n工程中的常见误区\n${q.pitfall}\n\n进一步思考\n${q.followUp}\n\n此回复为与当前题目关联的预设演示内容，未调用真实模型。`
  },
  async createSource(input) {
    await delay(350)
    const data = readData()
    const source = { ...input, id: `LOCAL-${crypto.randomUUID()}` }
    data.sources.unshift(source)
    persist(data)
    return source
  },
  async updateSource(source) {
    const data = readData()
    const i = data.sources.findIndex((s) => s.id === source.id)
    if (i < 0) throw new Error('资料已不存在。')
    data.sources[i] = source
    persist(data)
  },
  async deleteSource(id) {
    const data = readData()
    data.sources = data.sources.filter((s) => s.id !== id)
    persist(data)
  },
  async createInterview(input) {
    await delay(250)
    const data = readData()
    const ids = [...new Set(input.questionIds)]
      .filter((id) => data.questions.some((q) => q.id === id))
      .slice(0, input.limit)
    if (!ids.length) throw new Error('当前范围没有可用题目。')
    const session: InterviewSession = {
      ...input,
      questionIds: ids,
      id: crypto.randomUUID(),
      createdAt: new Date().toISOString(),
      status: '进行中',
      turns: [],
    }
    data.sessions.unshift(session)
    persist(data)
    return session
  },
  async submitAnswer(id, questionId, answer, turnId) {
    await delay(300)
    const data = readData()
    const session = data.sessions.find((s) => s.id === id)
    if (!session) throw new Error('会话不存在。')
    if (session.turns.some((t) => t.id === turnId)) return session
    if (session.status !== '进行中') throw new Error('本次面试已结束。')
    if (session.questionIds[session.turns.length] !== questionId)
      throw new Error('问题状态已变化，请刷新会话。')
    if (!answer.trim()) throw new Error('请先填写回答。')
    const question = data.questions.find((q) => q.id === questionId)!
    session.turns.push({ id: turnId, questionId, prompt: question.title, answer: answer.trim() })
    if (session.turns.length >= session.questionIds.length) session.status = '已结束'
    persist(data)
    return session
  },
  async finishInterview(id) {
    const data = readData()
    const session = data.sessions.find((s) => s.id === id)
    if (!session) throw new Error('会话不存在。')
    session.status = '已结束'
    persist(data)
    return session
  },
  async saveModel(config) {
    const data = readData()
    data.model = config
    persist(data)
  },
}
const baseUrl = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '')
async function request<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const timeout = AbortSignal.timeout(20000)
  const response = await fetch(`${baseUrl}${path}`, {
    method,
    credentials: 'same-origin',
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok)
    throw new Error(
      response.status === 401
        ? '登录已失效，请重新登录。'
        : `服务请求失败（${response.status}），请稍后重试。`,
    )
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T)
}
// Proposed HTTP contract; an unavailable backend never silently falls back to demo data.
const httpApi: InterviewApi = {
  load: (signal) => request('/bootstrap', 'GET', undefined, signal),
  updateStudy: (id, record) => request(`/questions/${encodeURIComponent(id)}/study`, 'PUT', record),
  ask: async (input, signal) =>
    (await request<{ text: string }>('/assistant/messages', 'POST', input, signal)).text,
  createSource: (source) => request('/sources', 'POST', source),
  updateSource: (source) => request(`/sources/${encodeURIComponent(source.id)}`, 'PUT', source),
  deleteSource: (id) => request(`/sources/${encodeURIComponent(id)}`, 'DELETE'),
  createInterview: (input) => request('/interviews', 'POST', input),
  submitAnswer: (id, questionId, answer, turnId) =>
    request(`/interviews/${encodeURIComponent(id)}/answers`, 'POST', {
      questionId,
      answer,
      turnId,
    }),
  finishInterview: (id) => request(`/interviews/${encodeURIComponent(id)}/finish`, 'POST'),
  saveModel: (config) => request('/model-config', config ? 'PUT' : 'DELETE', config || undefined),
}
export const api: InterviewApi = isMock ? mockApi : httpApi
