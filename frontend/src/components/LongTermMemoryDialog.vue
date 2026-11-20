<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppDialog from './AppDialog.vue'
import { longTermMemoryApi as api, type MemoryItem, type MemoryDetail, type MemoryForm, type MemorySettings } from '@/services/longTermMemoryApi'

const emit=defineEmits<{close:[]}>()
const router=useRouter(), rows=ref<MemoryItem[]>([]), detail=ref<MemoryDetail|null>(null)
const busy=ref(false), error=ref(''), notice=ref(''), query=ref(''), state=ref(''), kind=ref(''), cursor=ref<string|null>(null)
const settings=ref<MemorySettings|null>(null), jobs=ref<{status:string;error_code:string|null;created_at:string}[]>([])
const selected=ref(''), editing=ref(false), creationId=ref(''), baseline=ref('')
const empty=():MemoryForm=>({kind:'preference',topic:'',content:'',state:'active',pinned:false,locked:true})
const form=ref<MemoryForm>(empty()), dirty=computed(()=>editing.value&&JSON.stringify(form.value)!==baseline.value)
const kinds={fact:'补充事实',preference:'学习偏好',goal:'学习目标',observation:'学习观察'}
const states={active:'启用',inactive:'停用',needs_review:'待核对',superseded:'历史记录'}
let alive=true, generation=0
async function run(fn:()=>Promise<void>){if(busy.value)return;busy.value=true;error.value='';notice.value='';try{await fn()}catch(e){if(alive)error.value=e instanceof Error?e.message:'操作未完成'}finally{if(alive)busy.value=false}}
async function load(more=false){const data=await api.list(query.value,state.value,kind.value,more?cursor.value||'':'');if(alive){rows.value=more?[...rows.value,...data.items]:data.items;cursor.value=data.next_cursor}}
function mayDiscard(){return !dirty.value||confirm('记忆尚未保存，继续会丢弃这份草稿。')}
async function choose(item:MemoryItem){if(!mayDiscard())return;const request=++generation;editing.value=false;selected.value=item.id;detail.value=null;await run(async()=>{const value=await api.detail(item.id);if(alive&&request===generation)detail.value=value})}
function begin(item?:MemoryItem){if(!mayDiscard())return;creationId.value=crypto.randomUUID();selected.value=item?.id||'';form.value=item?{kind:item.kind,topic:item.topic,content:item.content,state:item.state,pinned:item.pinned,locked:true}:empty();baseline.value=JSON.stringify(form.value);editing.value=true}
function save(){void run(async()=>{const item=rows.value.find(x=>x.id===selected.value);const value=await api.save(item?.id||creationId.value,form.value,item?.row_version);if(!alive)return;editing.value=false;selected.value=value.id;await load();detail.value=await api.detail(value.id);notice.value='记忆已保存，后续相关模型调用将使用更新后的设置。'})}
function update(item:MemoryItem,patch:Partial<MemoryForm>){void run(async()=>{await api.save(item.id,{kind:item.kind,topic:item.topic,content:item.content,state:item.state,pinned:item.pinned,locked:item.locked,...patch},item.row_version);await load();if(selected.value===item.id)detail.value=await api.detail(item.id);notice.value='记忆状态已更新。'})}
function remove(item:MemoryItem){if(!confirm('删除这条长期记忆？它将停止用于后续调用，系统不会从旧来源自动恢复。原对话仍保留。'))return;void run(async()=>{await api.remove(item);if(selected.value===item.id){detail.value=null;selected.value='';editing.value=false}await load();notice.value='记忆已删除。'})}
function saveSettings(patch:Partial<MemorySettings>){void run(async()=>{if(!settings.value)return;settings.value=await api.saveSettings({...settings.value,...patch});notice.value='设置已更新。已发出的模型请求无法撤回。'})}
function clear(){if(!mayDiscard()||!confirm('清空全部长期记忆？已记录内容将停止使用并清理，旧对话不会重新导入；个人信息和原对话保留。'))return;void run(async()=>{await api.clear();editing.value=false;detail.value=null;selected.value='';await load();settings.value=await api.settings();notice.value='长期记忆已清空。'})}
function requestClose(){if(busy.value){notice.value='正在保存，请稍候。';return false}if(!mayDiscard())return false;emit('close');return true}
defineExpose({requestClose})
const removeGuard=router.beforeEach(to=>to.path==='/login'||(!busy.value&&mayDiscard()))
const removeAfter=router.afterEach((_to,_from,failure)=>{if(!failure)emit('close')})
function unload(e:BeforeUnloadEvent){if(dirty.value){e.preventDefault();e.returnValue=''}}
onMounted(()=>{window.addEventListener('beforeunload',unload);void run(async()=>{const [s,j]=await Promise.all([api.settings(),api.jobs()]);if(!alive)return;settings.value=s;jobs.value=j.items;await load()})})
onBeforeUnmount(()=>{alive=false;generation++;removeGuard();removeAfter();window.removeEventListener('beforeunload',unload)})
</script>

<template>
  <AppDialog open wide title="长期记忆" class="memory-dialog" @close="requestClose">
    <p class="muted">管理AI记住的学习偏好、补充事实和学习观察。个人信息中的档案保持独立，模型按当前场景选取相关背景。</p>
    <p v-if="error" role="alert" class="error-text">{{error}}</p><p v-if="notice" role="status" class="memory-notice">{{notice}}</p>
    <details class="memory-settings"><summary>个性化与自动记忆设置</summary>
      <p>自动整理会使用已配置的聊天模型处理新对话，可能产生费用，每天最多20次后台整理；不会导入启用前的旧对话。可以随时关闭。</p>
      <div v-if="settings" class="memory-options">
        <label><input type="checkbox" :checked="settings.use_profile" :disabled="busy" @change="saveSettings({use_profile:($event.target as HTMLInputElement).checked})" />使用个人信息中的背景</label>
        <label><input type="checkbox" :checked="settings.use_memory" :disabled="busy" @change="saveSettings({use_memory:($event.target as HTMLInputElement).checked})" />允许模型使用长期记忆</label>
        <label><input type="checkbox" :checked="settings.auto_record" :disabled="busy" @change="saveSettings({auto_record:($event.target as HTMLInputElement).checked})" />自动记录与维护新记忆</label>
      </div>
      <p v-if="jobs.length" class="muted">最近整理：{{new Date(jobs[0]!.created_at).toLocaleString()}} · {{jobs[0]!.status==='succeeded'?'已完成':jobs[0]!.status==='queued'?'等待整理':jobs[0]!.status==='running'?'正在整理':jobs[0]!.error_code||'已结束'}}</p>
    </details>
    <form class="memory-toolbar" @submit.prevent="run(()=>load())"><input v-model="query" aria-label="搜索记忆" placeholder="搜索记忆" maxlength="200" />
      <select v-model="kind" aria-label="记忆类型"><option value="">全部类型</option><option v-for="(label,key) in kinds" :key="key" :value="key">{{label}}</option></select>
      <select v-model="state" aria-label="记忆状态"><option value="">全部状态</option><option v-for="(label,key) in states" :key="key" :value="key">{{label}}</option></select>
      <button class="button secondary" :disabled="busy">查询</button><button type="button" class="button primary" :disabled="busy" @click="begin()">新增记忆</button>
    </form>
    <div class="memory-layout"><section aria-label="已记载的长期记忆">
      <p v-if="!rows.length" class="memory-empty">{{busy?'正在读取…':'尚无符合条件的记忆。可以手动添加，系统也会在新对话后自动整理。'}}</p>
      <article v-for="item in rows" :key="item.id" :class="['memory-card',{selected:selected===item.id}]">
        <button class="memory-select" :disabled="busy" @click="choose(item)"><strong>{{item.topic}}</strong><span>{{item.content}}</span></button>
        <div class="memory-tags"><span>{{kinds[item.kind]}}</span><span>{{states[item.state]}}</span><span>{{item.origin==='manual'?'手动':'自动'}}</span><span v-if="item.pinned">已固定</span><span v-if="item.locked">已锁定</span><span v-if="item.evidence_available===false">来源已不可用</span></div>
        <small class="muted">更新于 {{new Date(item.updated_at).toLocaleString()}}</small>
      </article><button v-if="cursor" class="button secondary" :disabled="busy" @click="run(()=>load(true))">加载更多记忆</button>
    </section>
    <section class="memory-editor" aria-label="记忆详情">
      <form v-if="editing" @submit.prevent="save"><h3>{{selected?'编辑记忆':'新增记忆'}}</h3><fieldset :disabled="busy">
        <label>主题<input v-model="form.topic" required maxlength="120" placeholder="例如：代码示例语言" /></label>
        <label>类型<select v-model="form.kind"><option v-for="(label,key) in kinds" :key="key" :value="key">{{label}}</option></select></label>
        <label>记忆内容<textarea v-model="form.content" required maxlength="1800" rows="8" placeholder="写下希望AI持续记住的内容" /></label>
        <label class="memory-check"><input v-model="form.pinned" type="checkbox" />相关场景优先使用</label>
        <label class="memory-check"><input v-model="form.locked" type="checkbox" />锁定，系统不能自动修改</label>
        <div class="memory-actions"><button class="button primary">保存记忆</button><button type="button" class="button secondary" @click="mayDiscard()&&(editing=false)">取消</button></div>
      </fieldset></form>
      <template v-else-if="detail"><h3>{{detail.topic}}</h3><p class="memory-body">{{detail.content}}</p>
        <div class="memory-actions"><button class="button primary" :disabled="busy" @click="begin(detail)">编辑</button><button class="button secondary" :disabled="busy" @click="update(detail,{state:detail.state==='active'?'inactive':'active'})">{{detail.state==='active'?'停用':'启用'}}</button><button class="button secondary" :disabled="busy" @click="update(detail,{pinned:!detail.pinned})">{{detail.pinned?'取消固定':'固定'}}</button><button class="button secondary" :disabled="busy" @click="update(detail,{locked:!detail.locked})">{{detail.locked?'解除锁定':'锁定'}}</button><button class="button danger" :disabled="busy" @click="remove(detail)">删除</button></div>
        <h4>记录依据</h4><p v-if="!detail.evidence.length" class="muted">{{detail.origin==='manual'?'由你手动填写。':'来源已不可用，这条自动记忆不会用于模型调用。'}}</p>
        <blockquote v-for="e in detail.evidence" :key="e.source_id"><small>{{e.title}} · {{new Date(e.created_at).toLocaleDateString()}}</small><p>{{e.quote}}</p></blockquote>
      </template><p v-else class="muted">选择一条记忆，查看完整内容和记录依据。手工编辑的内容默认锁定，优先于系统自动维护。</p>
    </section></div>
    <div class="memory-footer"><button class="button secondary" :disabled="busy" @click="run(()=>load())">刷新列表</button><button class="button danger" :disabled="busy||!rows.length" @click="clear">清空全部记忆</button></div>
  </AppDialog>
</template>
<style scoped>
.memory-dialog{width:min(1100px,calc(100vw - 24px))}.memory-settings{padding:15px;background:var(--soft);border-radius:12px;margin:18px 0}.memory-settings summary{cursor:pointer;font-weight:600}.memory-settings p{font-size:13px;line-height:1.7}.memory-options{display:grid;gap:10px}.memory-toolbar,.memory-actions,.memory-footer{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.memory-toolbar input{flex:1;min-width:150px}.memory-toolbar input,.memory-toolbar select,.memory-editor input,.memory-editor select,.memory-editor textarea{padding:10px;border:1px solid var(--line);border-radius:8px;font:inherit;max-width:100%}.memory-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:22px;margin:20px 0}.memory-card{border:1px solid var(--line);border-radius:12px;padding:15px;margin-bottom:10px}.memory-card.selected{border-color:var(--primary);background:var(--soft)}.memory-select{display:grid;gap:8px;text-align:left;width:100%;border:0;background:none;padding:0}.memory-select strong{font-size:15px}.memory-select span{font-size:13px;line-height:1.7;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}.memory-tags{display:flex;gap:8px;flex-wrap:wrap;font-size:11px;color:var(--muted);margin:10px 0}.memory-editor{border:1px solid var(--line);border-radius:12px;padding:22px;min-width:0;align-self:start}.memory-editor fieldset{display:grid;gap:16px;border:0;padding:0;min-width:0}.memory-editor label{display:grid;gap:8px;font-size:13px}.memory-editor .memory-check{display:flex;align-items:center}.memory-body,blockquote p{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.8}blockquote{border-left:3px solid #c5dcca;margin:16px 0;padding:4px 14px;font-size:13px}.memory-notice{color:#166346}.memory-empty{padding:25px;color:var(--muted);line-height:1.8}.memory-footer{justify-content:space-between;margin-top:20px}@media(max-width:720px){.memory-layout{grid-template-columns:minmax(0,1fr)}.memory-editor{padding:16px}}
</style>
