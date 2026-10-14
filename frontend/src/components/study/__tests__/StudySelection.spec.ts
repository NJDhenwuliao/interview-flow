import { describe, expect, it } from 'vitest'
import { selectionOffsets } from '@/composables/useTextSelection'

describe('server-verifiable source selections', () => {
  it('preserves Unicode code points, spaces and line breaks over text nodes', () => {
    const root = document.createElement('pre')
    root.append(document.createTextNode('a😀 '), document.createTextNode('b\nc'))
    const range = document.createRange()
    range.setStart(root.firstChild!, 1)
    range.setEnd(root.lastChild!, 2)
    expect(selectionOffsets(root, 'a😀 b\nc', range)).toEqual({ start_cp: 1, end_cp: 5, selected_text: '😀 b\n' })
  })
  it('rejects cross-root ranges, altered rendering and overlong ranges', () => {
    const root = document.createElement('pre')
    root.textContent = 'x'.repeat(601)
    const range = document.createRange()
    range.selectNodeContents(root)
    expect(selectionOffsets(root, root.textContent!, range)).toBeNull()
    root.textContent = 'source'
    range.selectNodeContents(root)
    expect(selectionOffsets(root, 'different', range)).toBeNull()
    const other = document.createTextNode('elsewhere')
    expect(root.contains(other)).toBe(false)
  })
})
