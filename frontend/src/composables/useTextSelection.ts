import { ref } from 'vue'
import type { StudyAnchor, StudyIntent } from '@/services/studyApi'

export interface StudySelection { anchor: StudyAnchor; intent: StudyIntent; text: string }

/** Range offsets are UTF-16; the API protocol uses Unicode code points. */
export function selectionOffsets(root: HTMLElement, original: string, range: Range) {
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)
    || root.textContent !== original || range.collapsed) return null
  const beforeStart = document.createRange()
  beforeStart.selectNodeContents(root)
  beforeStart.setEnd(range.startContainer, range.startOffset)
  const beforeEnd = document.createRange()
  beforeEnd.selectNodeContents(root)
  beforeEnd.setEnd(range.endContainer, range.endOffset)
  const start = Array.from(beforeStart.toString()).length, end = Array.from(beforeEnd.toString()).length
  const value = Array.from(original).slice(start, end).join('')
  if (!value.trim() || end - start > 600 || value !== range.toString()) return null
  return { start_cp: start, end_cp: end, selected_text: value }
}

export function useTextSelection() {
  const toolbar = ref<{ anchor: StudyAnchor; text: string; x: number; y: number } | null>(null)
  function capture(event: Event, anchor: StudyAnchor, original: string) {
    const root = event.currentTarget as HTMLElement
    const selection = window.getSelection()
    if (!selection?.rangeCount || selection.isCollapsed) { toolbar.value = null; return }
    const range = selection.getRangeAt(0)
    const offsets = selectionOffsets(root, original, range)
    if (!offsets) { toolbar.value = null; return }
    const rect = range.getBoundingClientRect()
    toolbar.value = {
      anchor: { ...anchor, ...offsets }, text: offsets.selected_text,
      x: Math.max(8, Math.min(rect.left, window.innerWidth - 300)),
      y: Math.max(8, Math.min(rect.bottom + 8, window.innerHeight - 56)),
    }
  }
  return { toolbar, capture }
}
