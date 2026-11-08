import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AnswerMarkdown from '../AnswerMarkdown.vue'
import { selectionOffsets } from '@/composables/useTextSelection'

describe('learning answer rendering', () => {
  it('renders code, tables and safe diagrams without executing source HTML', () => {
    const wrapper = mount(AnswerMarkdown, { props: { source: '## 原理\n**隔离**与`锁`\n\n| 隔离级别 | 特点 |\n| --- | --- |\n| RC | 快照 |\n\n```sql\nSELECT 1;\n```\n```mermaid\nflowchart TD\nA[开始] --> B{命中缓存}\nB -->|是| C[返回]\n```\n<script>alert(1)</script>' } })
    expect(wrapper.find('table').text()).toContain('RC')
    expect(wrapper.find('pre code').text()).toContain('SELECT 1;')
    expect(wrapper.find('svg').exists()).toBe(true)
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.text()).toContain('<script>alert(1)</script>')
  })

  it('maps repeated rendered text and Unicode to exact saved source positions', () => {
    const source = '😀 **事务**，再看**事务**和`锁`'
    const wrapper = mount(AnswerMarkdown, { props: { source } })
    const bold = wrapper.findAll('.bold')
    const range = document.createRange()
    range.setStart(bold[1]!.element.firstChild!, 0)
    range.setEnd(bold[1]!.element.firstChild!, 2)
    const at = Array.from(source.slice(0, source.lastIndexOf('事务'))).length
    expect(selectionOffsets(wrapper.element as HTMLElement, source, range)).toEqual({ start_cp: at, end_cp: at+2, selected_text: '事务' })
    range.setStart(bold[0]!.element.firstChild!, 0)
    expect(selectionOffsets(wrapper.element as HTMLElement, source, range)?.selected_text).toBe('事务**，再看**事务')
  })

  it('falls back to text for unsupported diagram directives', () => {
    const wrapper = mount(AnswerMarkdown, { props: { source: '```mermaid\nflowchart TD\nclick A "https://evil.test"\n```' } })
    expect(wrapper.find('svg').exists()).toBe(false)
    expect(wrapper.find('a').exists()).toBe(false)
  })
})
