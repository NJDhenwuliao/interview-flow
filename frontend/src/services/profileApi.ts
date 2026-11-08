import { request } from './liveApi'
export interface PersonalData {
  age: number | null; work_months: number | null; education: string; technical_stack: string
  work_experience: string; internships: string; projects: string; open_source: string; learning_goals: string
}
export interface PersonalProfile { data: PersonalData; row_version: number; latest_resume_id?: string | null }
export interface ResumeJob {
  id: string; status: string; stage: string; error_code: string | null; image_count: number; recognized_count: number
  proposal: { data: PersonalData; warnings: string[] } | null
}
export const emptyProfile = (): PersonalData => ({ age: null, work_months: null, education: '', technical_stack: '', work_experience: '', internships: '', projects: '', open_source: '', learning_goals: '' })
export const profileApi = {
  get: () => request<PersonalProfile>('/profile'),
  save: (data: PersonalData, row_version: number) => request<PersonalProfile>('/profile', { method:'PUT', body:{ data,row_version } }),
  extract: (asset_ids: string[], key: string) => request<{ id:string }>('/profile/resume-jobs', { method:'POST', body:{ asset_ids,consent:true },key }),
  job: (id: string) => request<ResumeJob>('/profile/resume-jobs/'+id),
  cancel: (id: string) => request<void>('/profile/resume-jobs/'+id+'/cancel', { method:'POST',body:{} }),
}
