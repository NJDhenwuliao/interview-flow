import { beforeEach, describe, expect, it } from 'vitest'
import { api } from '../api'

describe('mock service behavior', () => {
  beforeEach(() => localStorage.clear())
  it('restores preferences without changing mastery on read', async () => {
    await api.updateStudy('Q-103', { favorite: true, mastery: '未学习', note: '检查副作用幂等' })
    const data = await api.load()
    expect(data.study['Q-103']).toEqual({
      favorite: true,
      mastery: '未学习',
      note: '检查副作用幂等',
    })
  })
  it('deduplicates answer submission and prevents writes after completion', async () => {
    const session = await api.createInterview({
      role: 'Agent 开发工程师',
      company: '',
      experience: '1-3 年',
      minutes: 30,
      limit: 2,
      questionIds: ['Q-101', 'Q-102'],
    })
    await api.submitAnswer(session.id, 'Q-101', '分层评测。', 'turn-1')
    const replay = await api.submitAnswer(session.id, 'Q-101', '分层评测。', 'turn-1')
    expect(replay.turns).toHaveLength(1)
    await api.finishInterview(session.id)
    await expect(api.submitAnswer(session.id, 'Q-102', '重试。', 'turn-2')).rejects.toThrow(
      '已结束',
    )
  })
  it('rejects empty sessions and supports aborting assistant requests', async () => {
    await expect(
      api.createInterview({
        role: '',
        company: '',
        experience: '',
        minutes: 30,
        limit: 3,
        questionIds: [],
      }),
    ).rejects.toThrow('没有可用题目')
    const controller = new AbortController()
    controller.abort()
    await expect(
      api.ask({ questionId: 'Q-101', selection: '', message: '引用' }, controller.signal),
    ).rejects.toMatchObject({ name: 'AbortError' })
  })
  it('creates pending sources and deletes their associations', async () => {
    const source = await api.createSource({
      title: '测试',
      text: '问题',
      company: '',
      role: '',
      experience: '',
      date: '',
      internship: null,
      questionIds: [],
      status: '待审核',
      kind: '本机录入',
    })
    expect((await api.load()).sources[0]?.status).toBe('待审核')
    await api.deleteSource(source.id)
    expect((await api.load()).sources.some((s) => s.id === source.id)).toBe(false)
  })
  it('recovers from invalid stored JSON', async () => {
    localStorage.setItem('interviewflow.demo.v1', '{broken')
    expect((await api.load()).questions).toHaveLength(12)
  })
})
