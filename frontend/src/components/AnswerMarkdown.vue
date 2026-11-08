<script setup lang="ts">
import { computed } from 'vue'
import AnswerFlowchart from './AnswerFlowchart.vue'
const props = defineProps<{ source: string; code?: boolean }>()
type Piece = { text: string; start: number; style?: string }
type Line = { text: string; start: number }
type Block = { kind: string; lines: Line[]; language?: string }
const cp = (offset: number) => Array.from(props.source.slice(0, offset)).length
const blocks = computed(() => {
  const lines: Line[] = []; let offset = 0
  for (const text of props.source.split('\n')) { lines.push({ text, start: offset }); offset += text.length + 1 }
  if (props.code && !/^\s*```/m.test(props.source)) return [{ kind: 'code', lines }]
  const result: Block[] = []
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!, fence = /^\s*```(\w*)\s*$/.exec(line.text)
    if (fence) {
      const body: Line[] = []
      while (++i < lines.length && !/^\s*```\s*$/.test(lines[i]!.text)) body.push(lines[i]!)
      result.push({ kind: fence[1] === 'mermaid' ? 'diagram' : 'code', language: fence[1], lines: body }); continue
    }
    if (!line.text.trim()) continue
    if (line.text.includes('|') && i+1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i+1]!.text)) {
      const rows = [line]; i++
      while (i+1 < lines.length && lines[i+1]!.text.includes('|') && lines[i+1]!.text.trim()) rows.push(lines[++i]!)
      result.push({ kind: 'table', lines: rows }); continue
    }
    result.push({ kind: /^#{1,4}\s/.test(line.text) ? 'heading' : /^\s*(?:[-*+] |\d+[.)] )/.test(line.text) ? 'item' : 'paragraph', lines: [line] })
  }
  return result
})
function display(line: Line, strip = false): Line {
  const prefix = strip ? /^(?:#{1,4}\s+|\s*(?:[-*+]\s+|\d+[.)]\s+))/.exec(line.text)?.[0] || '' : ''
  return { text: line.text.slice(prefix.length), start: line.start+prefix.length }
}
function cells(line: Line) {
  const result: Line[] = []; let start = 0
  for (const value of line.text.split('|')) {
    const trim = value.trim(), left = value.length-value.trimStart().length
    if (trim) result.push({ text: trim, start: line.start+start+left })
    else if (start > 0 && start+value.length < line.text.length) result.push({ text: '', start: line.start+start })
    start += value.length+1
  }
  return result
}
function inline(line: Line): Piece[] {
  const result: Piece[] = []; let cursor = 0
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g
  for (const match of line.text.matchAll(pattern)) {
    const at = match.index!, token = match[0], edge = token.startsWith('**') ? 2 : 1
    if (at > cursor) result.push({ text: line.text.slice(cursor, at), start: cp(line.start+cursor) })
    result.push({ text: token.slice(edge, -edge), start: cp(line.start+at+edge), style: token[0] === '`' ? 'inline-code' : edge === 2 ? 'bold' : 'italic' })
    cursor = at+token.length
  }
  if (cursor < line.text.length) result.push({ text: line.text.slice(cursor), start: cp(line.start+cursor) })
  return result
}
</script>
<template>
  <div class="answer-markdown">
    <template v-for="(block, i) in blocks" :key="i">
      <AnswerFlowchart v-if="block.kind === 'diagram'" :source="block.lines.map(l => l.text).join('\n')" />
      <div v-else-if="block.kind === 'code'" class="code-block"><small v-if="block.language">{{ block.language }}</small><pre><code><template v-for="(line, n) in block.lines" :key="n"><span :data-source-start="cp(line.start)">{{ line.text }}</span>{{ n+1 < block.lines.length ? '\n' : '' }}</template></code></pre></div>
      <div v-else-if="block.kind === 'table'" class="table-scroll"><table><tbody>
        <tr v-for="(line, row) in block.lines" :key="row"><component :is="row === 0 ? 'th' : 'td'" v-for="(cell, col) in cells(line)" :key="col"><span v-for="(part, n) in inline(cell)" :key="n" :data-source-start="part.start" :class="part.style">{{ part.text }}</span></component></tr>
      </tbody></table></div>
      <component v-else :is="block.kind === 'heading' ? 'h4' : 'p'" :class="{ 'list-item': block.kind === 'item' }">
        <span v-if="block.kind === 'item'" aria-hidden="true">• </span><span v-for="(part, n) in inline(display(block.lines[0]!, block.kind !== 'paragraph'))" :key="n" :data-source-start="part.start" :class="part.style">{{ part.text }}</span>
      </component>
    </template>
  </div>
</template>
<style scoped>
.answer-markdown{line-height:1.9;overflow-wrap:anywhere;font-size:15px;color:#293b37}.answer-markdown p{margin:10px 0;white-space:pre-wrap}.answer-markdown h4{font-size:16px;margin:22px 0 10px;font-weight:650}.list-item{padding-left:12px}.bold{font-weight:650}.italic{font-style:italic}.inline-code{font-family:Consolas,monospace;background:#eef3f0;padding:2px 4px;border-radius:4px}.code-block{margin:16px 0;border:1px solid #dae4de;border-radius:10px;overflow:hidden;background:#f5f8f6}.code-block small{display:block;padding:6px 14px;background:#eaf0ec;color:#53695d}.code-block pre{padding:16px;margin:0;overflow:auto;white-space:pre;font:13px/1.8 Consolas,monospace}.table-scroll{overflow-x:auto;margin:16px 0}table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #dce5df;text-align:left;padding:10px 14px;min-width:90px}th{background:#edf5f0;font-weight:650}tr:nth-child(odd){background:#f8faf9}
</style>
