<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { voiceInterviewApi as api, type SpeechConfig } from '@/services/voiceInterviewApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
const busy=ref(false),error=ref(''),notice=ref(''),saved=ref<SpeechConfig|null>(null),models=ref<ModelConfig[]>([])
const form=reactive({ws_url:'wss://dashscope.aliyuncs.com/api-ws/v1/inference',asr_model:'paraformer-realtime-v2',tts_model:'cosyvoice-v3.5-flash',voice:'',api_key:'',chat_model_id:'',enabled:true})
const baseline=ref(JSON.stringify(form)),dirty=computed(()=>JSON.stringify(form)!==baseline.value)
let alive=true
defineExpose({busy,dirty})
function apply(config:SpeechConfig|null){saved.value=config;if(config)Object.assign(form,{...config,api_key:'',chat_model_id:config.chat_model_id||''});baseline.value=JSON.stringify(form)}
async function load(){busy.value=true;error.value='';try{const [config,choices]=await Promise.all([api.configuration(),extractionApi.models()]);if(alive){apply(config);models.value=choices.filter(m=>m.enabled)}}catch(e){if(alive)error.value=e instanceof Error?e.message:'读取配置失败'}finally{busy.value=false}}
async function save(){if(busy.value)return;busy.value=true;error.value='';notice.value='';try{const config=await api.saveConfiguration({row_version:saved.value?.row_version||0,ws_url:form.ws_url,asr_model:form.asr_model,tts_model:form.tts_model,voice:form.voice,chat_model_id:form.chat_model_id||null,enabled:form.enabled,...(form.api_key?{api_key:form.api_key}:{})});if(alive){apply(config);notice.value='实时语音配置已保存，未调用模型或语音服务。'}}catch(e){if(alive)error.value=e instanceof Error?e.message:'保存失败'}finally{form.api_key='';busy.value=false}}
onMounted(()=>void load());onBeforeUnmount(()=>{alive=false;form.api_key=''})
</script>
<template>
  <div class="speech-settings"><p class="muted">实时识别和发声使用百炼云端服务；密钥按当前用户加密保存。默认不保存录音，确认转录用于面试复盘。保存不会产生费用。</p>
    <p v-if="error" role="alert" class="error-text">{{error}}</p><p v-if="notice" role="status" class="speech-success">{{notice}}</p>
    <form @submit.prevent="save"><fieldset :disabled="busy"><div class="speech-grid">
      <label class="full">实时语音 WSS 地址<input v-model="form.ws_url" required maxlength="512" placeholder="wss://业务空间.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference" /></label>
      <label class="full">API Key {{saved?'（留空保留 '+saved.key_hint+'）':''}}<input v-model="form.api_key" type="password" autocomplete="new-password" :required="!saved" maxlength="512" /></label>
      <label>语音识别模型<input v-model="form.asr_model" required maxlength="100" /></label>
      <label>语音合成模型<input v-model="form.tts_model" required maxlength="100" /></label>
      <label>面试官音色 ID<input v-model="form.voice" required maxlength="100" placeholder="填写该模型支持的音色 ID" /></label>
      <label>实时对话模型<select v-model="form.chat_model_id"><option value="">使用默认聊天模型</option><option v-for="m in models" :key="m.id" :value="m.id">{{m.name}} · {{m.model}}</option></select></label>
    </div><p class="muted">建议选择响应快的对话模型。音色必须与合成模型版本匹配，请按百炼音色列表填写，不同版本不能保证通用。复盘仍使用本场绑定的聊天模型。</p>
    <label class="speech-check"><input v-model="form.enabled" type="checkbox" />启用实时语音</label><div class="speech-actions"><button class="button primary">{{busy?'正在保存…':'保存语音配置'}}</button><button class="button secondary" type="button" @click="load">重新读取</button></div>
    </fieldset></form><p class="muted">使用前需启动 LiveKit 媒体服务与独立 Voice Runtime。云语音地址填在这里；API 与运行器的 LIVEKIT_* 是另一组服务端连接配置。</p>
  </div>
</template>
<style scoped>
.speech-grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.speech-grid label{display:grid;gap:8px;font-size:14px}.full{grid-column:1/-1}input,select{padding:11px;border:1px solid var(--line);border-radius:8px;font:inherit;width:100%}fieldset{border:0;padding:0;margin:0}.speech-check{display:flex;align-items:center;gap:8px;font-size:14px}.speech-check input{width:auto}.speech-actions{display:flex;gap:12px;margin-top:20px}.speech-success{padding:12px;background:#edf6f0;color:#176647;border-radius:8px}.muted{font-size:13px;line-height:1.8}@media(max-width:650px){.speech-grid{grid-template-columns:1fr}}
</style>
