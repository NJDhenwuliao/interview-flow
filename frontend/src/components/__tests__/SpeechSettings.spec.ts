import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SpeechSettings from '@/components/SpeechSettings.vue'
import { voiceInterviewApi as api } from '@/services/voiceInterviewApi'
import { extractionApi } from '@/services/extractionApi'
vi.mock('@/services/voiceInterviewApi',()=>({voiceInterviewApi:{configuration:vi.fn(),saveConfiguration:vi.fn()}}))
vi.mock('@/services/extractionApi',()=>({extractionApi:{models:vi.fn()}}))
const config={id:'cfg',row_version:2,ws_url:'wss://dashscope.aliyuncs.com/api-ws/v1/inference',asr_model:'paraformer-realtime-v2',tts_model:'cosyvoice-v3.5-flash',voice:'account-voice',key_hint:'••••1234',chat_model_id:null,enabled:true}
beforeEach(()=>{vi.clearAllMocks();vi.mocked(api.configuration).mockResolvedValue(config);vi.mocked(extractionApi.models).mockResolvedValue([])})
describe('voice configuration',()=>{
 it('retains the encrypted key when saving other settings and gives clear feedback',async()=>{
  vi.mocked(api.saveConfiguration).mockResolvedValue({...config,row_version:3})
  const w=mount(SpeechSettings);await flushPromises()
  expect((w.get('input[type=password]').element as HTMLInputElement).value).toBe('')
  expect(w.text()).toContain('1234')
  await w.get('form').trigger('submit');await flushPromises()
  expect(api.saveConfiguration).toHaveBeenCalledWith(expect.objectContaining({row_version:2,voice:'account-voice'}))
  expect(vi.mocked(api.saveConfiguration).mock.calls[0]![0]).not.toHaveProperty('api_key')
  expect(w.text()).toContain('未调用模型或语音服务');w.unmount()
 })
})
