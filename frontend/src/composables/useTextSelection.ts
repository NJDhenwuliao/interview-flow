import { ref } from 'vue'
import type { StudyAnchor, StudyIntent } from '@/services/studyApi'

export interface StudySelection { anchor: StudyAnchor; intent: StudyIntent; text: string }

/** Range offsets are UTF-16; the API protocol uses Unicode code points. */
export function selectionOffsets(root: HTMLElement, original: string, range: Range) {
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)
    || range.collapsed) return null
  if (root.textContent !== original) return markdownSelectionOffsets(root, original, range)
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

/** Rendered Markdown carries exact source positions on its text spans. The API
 * still receives a verifiable slice of the saved source, including any markup
 * between the selected endpoints. Never guess via indexOf (repeated words). */
export function markdownSelectionOffsets(root: HTMLElement, original: string, range: Range) {
  function endpoint(container: Node, offset: number, end: boolean): number | null {
    let node = container, at = offset
    if (node.nodeType !== Node.TEXT_NODE) {
      const child = node.childNodes[end ? at-1 : at]
      if (!child) return null
      node = child
      while (node.nodeType !== Node.TEXT_NODE && node.childNodes.length) node = end ? node.lastChild! : node.firstChild!
      at = end ? node.textContent?.length || 0 : 0
    }
    const span = node.parentElement?.closest<HTMLElement>('[data-source-start]')
    if (!span || !root.contains(span) || span.childNodes.length !== 1 || span.firstChild !== node) return null
    const start = Number(span.dataset.sourceStart)
    if (!Number.isInteger(start) || start < 0) return null
    const text = span.textContent || '', points = Array.from(original)
    if (points.slice(start, start+Array.from(text).length).join('') !== text) return null
    return start+Array.from(text.slice(0, at)).length
  }
  const start = endpoint(range.startContainer, range.startOffset, false), end = endpoint(range.endContainer, range.endOffset, true)
  if (start === null || end === null || start >= end || end-start > 600) return null
  const value = Array.from(original).slice(start, end).join('')
  return value.trim() ? { start_cp: start, end_cp: end, selected_text: value } : null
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
