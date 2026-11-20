import { request } from './liveApi'

export interface SpeechConfig {
  id:string;ws_url:string;asr_model:string;tts_model:string;voice:string;key_hint:string
  chat_model_id:string|null;enabled:boolean;row_version:number
}
export interface VoiceState {
  state:string;activity:string;epoch:number;error_code:string|null;runtime_ready:boolean;command_version:number
  transcripts:{answer_id:string;body:string;revision:number;created_at:string}[]
}
export interface VoiceTicket {url:string;room:string;epoch:number;identity:string;token:string}
const path=(id:string)=>`/mock-interviews/${encodeURIComponent(id)}/voice`
export const voiceInterviewApi={
  configuration:()=>request<SpeechConfig|null>('/speech-config'),
  saveConfiguration:(body:Omit<SpeechConfig,'id'|'key_hint'> & {api_key?:string})=>request<SpeechConfig>('/speech-config',{method:'PUT',body}),
  connect:(id:string,takeover=false,key:string=crypto.randomUUID())=>request<VoiceTicket>(path(id)+'/connect',{method:'POST',body:{takeover},key}),
  state:(id:string)=>request<VoiceState>(path(id)),
  command:(id:string,epoch:number,command:string,key:string=crypto.randomUUID())=>request<VoiceState>(path(id)+'/commands',{method:'POST',body:{epoch,command},key}),
  correct:(id:string,epoch:number,answer_id:string,revision:number,body:string)=>request<{answer_id:string;body:string;revision:number}>(path(id)+'/transcript',{method:'PUT',body:{epoch,answer_id,revision,body}}),
}
