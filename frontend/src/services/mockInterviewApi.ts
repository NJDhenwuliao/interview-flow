import { request } from './liveApi'
import type { PracticeSuggestion } from '@/services/practiceApi'

export interface MockMessage { id:string; sequence_no:number; role:'user'|'assistant';body:string;action:string;topic:string;root_id:string;intent:string;submission_key?:string|null }
export interface MockSession {
  interaction_mode?:'text'|'voice'
  id:string;role:string;company:string;minutes:number;status:string;row_version:number;turn_count:number
  current_question_id:string|null;current_job_id:string|null;elapsed_seconds:number;waiting_since:string|null
  error_code:string|null;report_status:string;created_at:string;event_cursor:number;messages:MockMessage[]
  progress?:string;draft:{body:string;question_id:string|null;row_version:number}
  can_retry?:boolean;retry_blocked_reason?:string|null;job_status?:string|null
}
export interface MockReviewResult {
  score:number;rationale:string;competencies:string[];dimensions:{name:string;score:number;reason:string}[]
  evidence:{message_id:string;quote:string}[];shortcomings:{issue:string;why:string;improvement:string}[]
  improved_answer:string;explanation:string;limitations:string
}
export interface MockReport {status:string;score:number|null;limitations:string;competencies:{name:string;weight:number;covered:boolean}[]
  practice_suggestions?: PracticeSuggestion[]
  practice_available?: boolean
  reviews:{root_id:string;job_id:string;question:string;topic:string;status:string;error_code:string|null;can_retry?:boolean;retry_blocked_reason?:string|null;result:MockReviewResult|null;sources:{id:string;title:string}[]}[]}
const path=(id:string)=>`/mock-interviews/${encodeURIComponent(id)}`
export const mockInterviewApi={
  list:(before='')=>request<{items:Pick<MockSession,'id'|'role'|'company'|'status'|'created_at'|'report_status'>[];next_cursor:string|null}>(`/mock-interviews${before?'?before='+before:''}`),
  create:(body:{role:string;company:string;jd:string;minutes:15|30|45;use_bank:boolean;consent:true;interaction_mode?:'text'|'voice'},key:string)=>request<MockSession>('/mock-interviews',{method:'POST',body,key}),
  detail:(id:string)=>request<MockSession>(path(id)),
  send:(id:string,body:{row_version:number;current_question_id:string;body:string;intent:string},key:string)=>request<MockSession>(path(id)+'/messages',{method:'POST',body,key}),
  action:(id:string,action:string,row_version:number,key:string)=>request<MockSession>(path(id)+'/'+action,{method:'POST',body:{row_version},key}),
  draft:(id:string,body:MockSession['draft'])=>request<MockSession['draft']>(path(id)+'/draft',{method:'PUT',body:{question_id:body.question_id,body:body.body,row_version:body.row_version}}),
  report:(id:string)=>request<MockReport>(path(id)+'/report'),
  retryReview:(id:string,root:string,key:string)=>request<{id:string}>(path(id)+`/report/${root}/retry`,{method:'POST',body:{},key}),
  explain:(id:string,root_id:string,question:string,key:string)=>request<{id:string}>(path(id)+'/explanations',{method:'POST',body:{root_id,question},key}),
  explanation:(id:string,job:string)=>request<{status:string;error_code:string|null;result:{body:string}|null;progress?:string}>(path(id)+`/explanations/${job}`),
}
