// Only durable command identifiers are stored. No question, source text or key.
export interface PendingStudySend {
  key: string
  questionId: string
  threadId: string
  retryJobId: string | null
  body: { row_version: number; preview_id: string; preview_hash: string; consent: true }
}
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const storageKey = (owner: string) => `interviewflow:study-pending:${owner}`
export function readPendingStudy(owner: string): PendingStudySend | null {
  if (!owner) return null
  try {
    const value = JSON.parse(sessionStorage.getItem(storageKey(owner)) || 'null') as PendingStudySend | null
    if (!value || ![value.key, value.questionId, value.threadId, value.body?.preview_id].every(id => uuid.test(id))
      || (value.retryJobId !== null && !uuid.test(value.retryJobId))
      || !/^[a-f0-9]{64}$/.test(value.body?.preview_hash)
      || !Number.isInteger(value.body.row_version) || value.body.row_version < 1 || value.body.consent !== true) return null
    return value
  } catch { return null }
}
export function storePendingStudy(owner: string, value: PendingStudySend | null) {
  if (!owner) return
  // Storage can be disabled. The component still keeps the receipt in memory.
  try {
    if (value) sessionStorage.setItem(storageKey(owner), JSON.stringify(value))
    else sessionStorage.removeItem(storageKey(owner))
  } catch { /* in-memory recovery remains available */ }
}
