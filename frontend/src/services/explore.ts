import type { AppData, Filters, QuestionResult } from '@/types/domain'

export const defaultFilters = (): Filters => ({
  search: '',
  topic: '',
  company: '',
  difficulty: '',
  role: '',
  experience: '',
  internship: '',
  from: '',
  to: '',
  favorite: false,
  sort: 'frequency',
})

export function explore(data: AppData, filters: Filters) {
  const sources = data.sources.filter(
    (s) =>
      s.status === '已入库' &&
      (!filters.company || s.company === filters.company) &&
      (!filters.role || s.role === filters.role) &&
      (!filters.experience || s.experience === filters.experience) &&
      (!filters.internship ||
        (filters.internship === 'unknown'
          ? s.internship === null
          : s.internship === (filters.internship === 'yes'))) &&
      (!filters.from || s.date >= filters.from) &&
      (!filters.to || s.date <= filters.to),
  )
  const search = filters.search.toLocaleLowerCase().trim()
  const rows: QuestionResult[] = data.questions.flatMap((question) => {
    const related = sources.filter((s) => s.questionIds.includes(question.id))
    if (
      !related.length ||
      (filters.topic && question.topic !== filters.topic) ||
      (filters.difficulty && question.difficulty !== filters.difficulty) ||
      (filters.favorite && !data.study[question.id]?.favorite) ||
      (search &&
        !`${question.id} ${question.title} ${question.tags.join(' ')} ${question.summary}`
          .toLocaleLowerCase()
          .includes(search))
    )
      return []
    return [{ question, sources: related, count: related.length }]
  })
  rows.sort((a, b) =>
    filters.sort === 'id'
      ? a.question.id.localeCompare(b.question.id)
      : b.count - a.count || a.question.id.localeCompare(b.question.id),
  )
  return {
    rows,
    sources,
    companyCount: new Set(sources.map((s) => s.company)).size,
    occurrences: sources.reduce((n, s) => n + s.questionIds.length, 0),
  }
}
