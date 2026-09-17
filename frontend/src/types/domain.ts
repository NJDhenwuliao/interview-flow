export type Topic = 'RAG' | 'Agent 编排' | '工具调用' | '可观测性' | '模型评测'
export type Mastery = '未学习' | '待复习' | '基本掌握'
export interface Question {
  id: string
  title: string
  topic: Topic
  tags: string[]
  difficulty: '中等' | '较难'
  summary: string
  points: string[]
  sections: { title: string; body: string }[]
  pitfall: string
  followUp: string
  code?: string
}
export interface SourceDocument {
  id: string
  title: string
  company: string
  role: string
  experience: string
  internship: boolean | null
  date: string
  text: string
  questionIds: string[]
  status: '已入库' | '待审核'
  kind: '演示材料' | '本机录入'
}
export interface StudyRecord {
  favorite: boolean
  mastery: Mastery
  note: string
}
export interface InterviewTurn {
  id: string
  questionId: string
  prompt: string
  answer: string
}
export interface InterviewSession {
  id: string
  role: string
  company: string
  experience: string
  limit: number
  minutes: number
  createdAt: string
  status: '进行中' | '已结束'
  questionIds: string[]
  turns: InterviewTurn[]
}
export interface ModelConfig {
  name: string
  model: string
  baseUrl: string
}
export interface AppData {
  questions: Question[]
  sources: SourceDocument[]
  study: Record<string, StudyRecord>
  sessions: InterviewSession[]
  model: ModelConfig | null
}
export interface Filters {
  search: string
  topic: string
  company: string
  difficulty: string
  role: string
  experience: string
  internship: string
  from: string
  to: string
  favorite: boolean
  sort: string
}
export interface QuestionResult {
  question: Question
  sources: SourceDocument[]
  count: number
}
export interface AskRequest {
  questionId: string
  selection: string
  message: string
}
export interface ChatMessage {
  role: 'user' | 'assistant'
  text: string
}
export interface CreateInterview {
  role: string
  company: string
  experience: string
  limit: number
  minutes: number
  questionIds: string[]
}
export interface InterviewApi {
  load(signal?: AbortSignal): Promise<AppData>
  updateStudy(id: string, record: StudyRecord): Promise<void>
  ask(request: AskRequest, signal?: AbortSignal): Promise<string>
  createSource(source: Omit<SourceDocument, 'id'>): Promise<SourceDocument>
  updateSource(source: SourceDocument): Promise<void>
  deleteSource(id: string): Promise<void>
  createInterview(input: CreateInterview): Promise<InterviewSession>
  submitAnswer(
    id: string,
    questionId: string,
    answer: string,
    turnId: string,
  ): Promise<InterviewSession>
  finishInterview(id: string): Promise<InterviewSession>
  saveModel(config: ModelConfig | null): Promise<void>
}
