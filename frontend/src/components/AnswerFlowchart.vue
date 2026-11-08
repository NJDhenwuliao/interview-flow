<script setup lang="ts">
import { computed, useId } from 'vue'
const props = defineProps<{ source: string }>()
const arrow = 'flow-arrow-'+useId().replace(/[^a-z0-9-]/gi, '')
// Deliberately bounded grammar: no Mermaid runtime, HTML, links or directives.
const diagram = computed(() => {
  const lines = props.source.trim().split('\n').map(l => l.trim()).filter(Boolean)
  if (!/^flowchart (TD|TB|LR)$/.test(lines.shift() || '') || lines.length > 30) return null
  const nodes = new Map<string, { id: string; label: string; decision: boolean }>()
  const edges: { from: string; to: string; label: string }[] = []
  function node(value: string) {
    const match = /^([A-Za-z][A-Za-z0-9_]{0,19})(?:\[([^\]\n]{1,70})\]|\{([^}\n]{1,70})\})?$/.exec(value.trim())
    if (!match) return null
    const id = match[1]!, label = (match[2] || match[3] || id).replace(/^"|"$/g, '')
    if (!nodes.has(id) || match[2] || match[3]) nodes.set(id, { id, label, decision: !!match[3] })
    return id
  }
  for (const line of lines) {
    const edge = /^(.+?)\s*-->\s*(?:\|([^|]{1,30})\|\s*)?(.+?)\s*;?$/.exec(line)
    if (edge) {
      const from = node(edge[1]!), to = node(edge[3]!)
      if (!from || !to) return null
      edges.push({ from, to, label: edge[2] || '' })
    } else if (!node(line.replace(/;$/, ''))) return null
  }
  if (!nodes.size || nodes.size > 10) return null
  const horizontal = /^flowchart LR/.test(props.source.trim()), values = [...nodes.values()]
  const positions = values.map((n, i) => ({ ...n, x: horizontal ? 110+i*240 : 170, y: horizontal ? 95 : 55+i*115 }))
  const find = (id: string) => positions.find(n => n.id === id)!
  return { nodes: positions, horizontal, edges: edges.map(e => ({ ...e, a: find(e.from), b: find(e.to) })),
    width: horizontal ? values.length*240 : 340, height: horizontal ? 210 : values.length*115 }
})
</script>
<template>
  <figure v-if="diagram" class="flowchart"><figcaption>流程示意</figcaption>
    <svg :viewBox="`0 0 ${diagram.width} ${diagram.height}`" :style="{ minWidth: diagram.horizontal ? diagram.width+'px' : '280px' }" role="img" aria-label="学习流程图">
      <defs><marker :id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#568976" /></marker></defs>
      <g v-for="(edge, i) in diagram.edges" :key="i">
        <path :d="diagram.horizontal ? `M${edge.a.x+90},${edge.a.y} L${edge.b.x-95},${edge.b.y}` : `M${edge.a.x},${edge.a.y+30} L${edge.b.x},${edge.b.y-35}`" fill="none" stroke="#568976" stroke-width="2" :marker-end="`url(#${arrow})`" />
        <text :x="(edge.a.x+edge.b.x)/2+(diagram.horizontal ? 0 : 20)" :y="(edge.a.y+edge.b.y)/2-8" text-anchor="middle">{{ edge.label }}</text>
      </g>
      <g v-for="node in diagram.nodes" :key="node.id">
        <polygon v-if="node.decision" :points="`${node.x},${node.y-35} ${node.x+100},${node.y} ${node.x},${node.y+35} ${node.x-100},${node.y}`" fill="#fff6dd" stroke="#c8ae63" />
        <rect v-else :x="node.x-90" :y="node.y-30" width="180" height="60" rx="10" fill="#eef7f1" stroke="#85b49b" />
        <text :x="node.x" :y="node.y+5" text-anchor="middle"><title>{{ node.label }}</title>{{ Array.from(node.label).length > 12 ? Array.from(node.label).slice(0, 11).join('')+'…' : node.label }}</text>
      </g>
    </svg>
    <details><summary>查看流程图文字</summary><pre>{{ source }}</pre></details>
  </figure>
  <pre v-else class="flow-fallback">{{ source }}</pre>
</template>
<style scoped>
.flowchart{margin:18px 0;border:1px solid #dce8df;border-radius:12px;padding:16px;overflow:auto;background:#fbfdfb}.flowchart figcaption{font-size:12px;color:#577461}.flowchart svg{display:block;width:100%;max-height:800px}.flowchart text{font:13px system-ui;fill:#294d3e}.flowchart details{font-size:12px;color:#577461}.flowchart pre,.flow-fallback{white-space:pre-wrap;font:13px/1.8 Consolas,monospace}
</style>
