import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useVoiceInterview } from '@/composables/useVoiceInterview'
import { voiceInterviewApi as api } from '@/services/voiceInterviewApi'
const f=vi.hoisted(()=>({listeners:new Map<string,(...args:unknown[])=>void>(),stop:vi.fn(),disconnect:vi.fn(),publish:vi.fn(),rpc:vi.fn()}))
vi.mock('livekit-client',()=>({
 RoomEvent:{TrackSubscribed:'track',TranscriptionReceived:'caption',DataReceived:'data',Reconnecting:'reconnecting',Reconnected:'reconnected',Disconnected:'disconnected'},Track:{Kind:{Audio:'audio'}},
 Room:class{remoteParticipants=new Map([['agent',{identity:'agent',isAgent:true}]]);localParticipant={audioTrackPublications:new Map([['mic',{track:{stop:f.stop}}]]),setMicrophoneEnabled:f.publish,performRpc:f.rpc};on(name:string,cb:(...args:unknown[])=>void){f.listeners.set(name,cb);return this}async connect(){}async startAudio(){}async disconnect(){f.disconnect()}},
}))
vi.mock('@/services/voiceInterviewApi',()=>({voiceInterviewApi:{connect:vi.fn(),state:vi.fn(),command:vi.fn()}}))
afterEach(()=>{vi.unstubAllGlobals();vi.useRealTimers();vi.clearAllMocks();f.listeners.clear()})
describe('voice session ownership',()=>{
 it('ignores stale events and stops local capture when the view is closed',async()=>{
  vi.useFakeTimers()
  const probeStop=vi.fn();vi.stubGlobal('navigator',{mediaDevices:{getUserMedia:vi.fn().mockResolvedValue({getTracks:()=>[{stop:probeStop}]})}})
  vi.mocked(api.connect).mockResolvedValue({url:'ws://localhost',room:'test',token:'offline',identity:'candidate',epoch:4})
  vi.mocked(api.state).mockResolvedValue({state:'active',activity:'listening',epoch:4,error_code:null,runtime_ready:true,command_version:0,transcripts:[]})
  let voice!:ReturnType<typeof useVoiceInterview>
  const w=mount(defineComponent({setup(){voice=useVoiceInterview('s',vi.fn());return()=>null}}))
  await voice.start();await flushPromises()
  const data=f.listeners.get('data')!
  const event=(epoch:number,kind:string)=>new TextEncoder().encode(JSON.stringify({epoch,kind,code:'invalid'}))
  data(event(3,'error'),{isAgent:true},null,'interviewflow.voice')
  expect(voice.error.value).toBe('')
  data(event(4,'ready'),{isAgent:true},null,'interviewflow.voice');expect(voice.ready.value).toBe(true)
  data(event(4,'error'),{isAgent:false},null,'interviewflow.voice');expect(voice.error.value).toBe('')
  w.unmount();await flushPromises();expect(f.stop).toHaveBeenCalled();expect(f.disconnect).toHaveBeenCalled();expect(probeStop).toHaveBeenCalled()
 })
})
