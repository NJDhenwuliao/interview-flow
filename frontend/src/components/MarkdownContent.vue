<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ source: string }>()
type Block = { kind: 'heading' | 'paragraph' | 'list' | 'code'; level?: number; text: string; ordered?: boolean }
const blocks = computed<Block[]>(() => {
  const lines = props.source.replace(/\r\n?/g, '\n').split('\n')
  const result: Block[] = []
  let paragraph: string[] = [], list: string[] = [], code: string[] = [], fence = false
  const flushParagraph = () => { if (paragraph.length) result.push({ kind: 'paragraph', text: paragraph.join('\n') }); paragraph = [] }
  const flushList = () => { if (list.length) result.push({ kind: 'list', text: list.join('\n'), ordered: /^\d+[.)]\s/.test(list[0]!) }); list = [] }
  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      flushParagraph(); flushList()
      if (fence) { result.push({ kind: 'code', text: code.join('\n') }); code = [] }
      fence = !fence
      continue
    }
    if (fence) { code.push(line); continue }
    const heading = /^(#{1,4})\s+(.+)$/.exec(line)
    const item = /^\s*(?:[-*+]\s+|\d+[.)]\s+)(.+)$/.exec(line)
    if (heading) { flushParagraph(); flushList(); result.push({ kind: 'heading', level: heading[1]!.length, text: heading[2]! }) }
    else if (item) { flushParagraph(); list.push(line.trim()) }
    else if (!line.trim()) { flushParagraph(); flushList() }
    else { flushList(); paragraph.push(line) }
  }
  flushParagraph(); flushList()
  if (fence) result.push({ kind: 'code', text: code.join('\n') })
  return result
})
function inline(text: string) {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*]+)\*/g, '<em>$1</em>')
    .replace(/\[([^\]]+)\]\((https:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\n/g, '<br>')
}
function listItems(block: Block) {
  return block.text.split('\n').map(line => line.replace(/^(?:[-*+]\s+|\d+[.)]\s+)/, ''))
}
</script>
<template>
  <div class="markdown-content">
    <template v-for="(block, i) in blocks" :key="i">
      <component v-if="block.kind === 'heading'" :is="`h${block.level}`" v-html="inline(block.text)" />
      <p v-else-if="block.kind === 'paragraph'" v-html="inline(block.text)" />
      <pre v-else-if="block.kind === 'code'"><code>{{ block.text }}</code></pre>
      <ol v-else-if="block.ordered"><li v-for="(item, n) in listItems(block)" :key="n" v-html="inline(item)" /></ol>
      <ul v-else><li v-for="(item, n) in listItems(block)" :key="n" v-html="inline(item)" /></ul>
    </template>
  </div>
</template>
<style scoped>
.markdown-content{font-size:14px;line-height:1.8;overflow-wrap:anywhere}.markdown-content :deep(p){margin:8px 0}.markdown-content :deep(h1),.markdown-content :deep(h2),.markdown-content :deep(h3),.markdown-content :deep(h4){font-size:14px;font-weight:650;margin:12px 0 6px}.markdown-content :deep(ul),.markdown-content :deep(ol){padding-left:22px;margin:8px 0}.markdown-content :deep(li){padding-left:3px;margin:3px 0}.markdown-content :deep(pre){white-space:pre-wrap;background:#f3f6f4;padding:12px;border-radius:6px;overflow:auto}.markdown-content :deep(code){font-family:ui-monospace,SFMono-Regular,Consolas,monospace;background:#eef2ef;padding:1px 4px;border-radius:3px}.markdown-content :deep(pre code){background:none;padding:0}.markdown-content :deep(a){color:#087f70;text-decoration:underline}
</style>
