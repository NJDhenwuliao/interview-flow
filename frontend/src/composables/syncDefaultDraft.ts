import type { Ref } from 'vue'

// Refresh server versions without replacing unsaved fields or credentials.
export function syncDefaultDraft<T extends { id: string; is_default: boolean }>(
  editing: Ref<T | null>, form: { is_default: boolean }, snapshot: Ref<string>, rows: T[],
) {
  if (!editing.value) return
  const current = rows.find(row => row.id === editing.value?.id)
  if (!current) return
  // A concurrent edit to endpoint/model/etc. must still fail CAS on save.
  const previous = editing.value
  if (Object.keys({ ...previous, ...current }).some(key =>
    !['row_version', 'is_default'].includes(key) &&
    previous[key as keyof T] !== current[key as keyof T])) return
  const baseline = JSON.parse(snapshot.value)
  if (form.is_default === baseline.is_default) form.is_default = current.is_default
  baseline.is_default = current.is_default
  snapshot.value = JSON.stringify(baseline)
  editing.value = current
}
