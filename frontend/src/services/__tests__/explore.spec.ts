import { describe, expect, it } from 'vitest'
import { createFixtureData } from '@/data/fixtures'
import { defaultFilters, explore } from '../explore'

describe('exploration data contract', () => {
  it('counts actual unique sources and questions', () => {
    const result = explore(createFixtureData(), defaultFilters())
    expect(result.sources).toHaveLength(48)
    expect(result.rows).toHaveLength(12)
    expect(result.companyCount).toBe(5)
    expect(result.rows.find((r) => r.question.id === 'Q-101')?.count).toBe(18)
  })
  it('filters source metadata before calculating question coverage', () => {
    const result = explore(createFixtureData(), { ...defaultFilters(), company: '云序科技' })
    expect(result.sources).toHaveLength(10)
    expect(result.companyCount).toBe(1)
    expect(result.rows.every((row) => row.sources.every((s) => s.company === '云序科技'))).toBe(
      true,
    )
  })
  it('keeps unknown internship distinct from non-internship', () => {
    const data = createFixtureData()
    data.sources[0]!.internship = null
    expect(explore(data, { ...defaultFilters(), internship: 'no' }).sources).toHaveLength(47)
    expect(explore(data, { ...defaultFilters(), internship: 'unknown' }).sources).toHaveLength(1)
  })
  it('excludes unreviewed sources and supports empty and favorite filters', () => {
    const data = createFixtureData()
    data.sources[0]!.status = '待审核'
    expect(explore(data, defaultFilters()).sources).toHaveLength(47)
    expect(
      explore(data, { ...defaultFilters(), favorite: true }).rows.map((r) => r.question.id),
    ).toEqual(['Q-101'])
    expect(explore(data, { ...defaultFilters(), search: '不存在的测试内容' }).rows).toHaveLength(0)
  })
  it('applies topic, search and date together', () => {
    const data = createFixtureData()
    const result = explore(data, {
      ...defaultFilters(),
      topic: 'RAG',
      search: '评估',
      from: '2026-09-01',
      to: '2026-09-03',
    })
    expect(result.sources).toHaveLength(3)
    expect(result.rows.map((r) => r.question.id)).toEqual(['Q-101'])
  })
})
