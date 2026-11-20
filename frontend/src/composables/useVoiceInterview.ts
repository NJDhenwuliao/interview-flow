import { computed, onBeforeUnmount, ref } from 'vue'
import { Room, RoomEvent, Track, type RemoteParticipant, type RemoteTrack, type TranscriptionSegment } from 'livekit-client'
import { ApiError } from '@/services/liveApi'
import { voiceInterviewApi as api, type VoiceState, type VoiceTicket } from '@/services/voiceInterviewApi'

export function useVoiceInterview(sid:string,onChange:()=>void){
  const connected=ref(false),ready=ref(false),busy=ref(false),muted=ref(false),error=ref(''),activity=ref('idle')
  const epoch=ref(0),state=ref<VoiceState|null>(null),partial=ref(''),spoken=ref(''),volume=ref(0),checking=ref(false),takeover=ref(false)
  const status=computed(()=>!connected.value?'尚未连接':!ready.value?'正在准备语音':({listening:'正在听你回答',thinking:'正在回应',speaking:'面试官正在说话',idle:'等待继续'} as Record<string,string>)[activity.value]||'正在连接')
  let room:Room|null=null,alive=true,poll:ReturnType<typeof setInterval>|undefined,preview:MediaStream|null=null,context:AudioContext|null=null,frame=0
  let outputEnabled=true,connectingKey:string|null=null,refreshing=false
  let readinessTimer:ReturnType<typeof setTimeout>|undefined
  const audios=new Set<HTMLMediaElement>()
  function gate(enabled:boolean){outputEnabled=enabled;for(const audio of audios)audio.muted=!enabled}
  async function stopPreview(){cancelAnimationFrame(frame);preview?.getTracks().forEach(t=>t.stop());preview=null;await context?.close();context=null;checking.value=false;volume.value=0}
  async function checkDevice(deviceId=''){
    await stopPreview();error.value=''
    if(!navigator.mediaDevices?.getUserMedia){error.value='请使用 Chrome / Edge，并通过 localhost 或 HTTPS 打开。';return}
    try{
      preview=await navigator.mediaDevices.getUserMedia({audio:{...(deviceId?{deviceId:{exact:deviceId}}:{}),echoCancellation:true,noiseSuppression:true,autoGainControl:true}})
      if(!alive){await stopPreview();return}
      context=new AudioContext();const analyser=context.createAnalyser();analyser.fftSize=256
      context.createMediaStreamSource(preview).connect(analyser);const buffer=new Uint8Array(analyser.frequencyBinCount)
      checking.value=true
      const measure=()=>{if(!checking.value)return;analyser.getByteTimeDomainData(buffer);volume.value=Math.min(100,Math.sqrt(buffer.reduce((sum,n)=>sum+(n-128)**2,0)/buffer.length)*5);frame=requestAnimationFrame(measure)};measure()
    }catch{await stopPreview();error.value='无法访问麦克风，请允许浏览器权限并检查设备是否被占用。'}
  }
  async function testSpeaker(){const audio=new AudioContext();try{await audio.resume();const tone=audio.createOscillator(),gain=audio.createGain();gain.gain.value=0.08;tone.frequency.value=520;tone.connect(gain).connect(audio.destination);tone.start();tone.stop(audio.currentTime+0.25);tone.onended=()=>void audio.close()}catch{await audio.close();error.value='浏览器尚未允许播放声音，请点击后重试。'}}
  function subscribed(track:RemoteTrack,_publication:unknown,participant:RemoteParticipant){if(!participant.isAgent||track.kind!==Track.Kind.Audio)return;const audio=track.attach();audio.autoplay=true;audio.muted=!outputEnabled;audio.style.display='none';document.body.append(audio);audios.add(audio);void audio.play().catch(()=>{error.value='浏览器阻止了声音播放，请点击“允许播放”。'})}
  async function allowAudio(){await room?.startAudio();for(const a of audios)await a.play()}
  function transcribed(segments:TranscriptionSegment[],participant?:{isAgent:boolean}){if(participant?.isAgent&&segments.length)spoken.value=segments[segments.length-1]!.text}
  async function refresh(){if(refreshing||!alive)return;refreshing=true;try{const next=await api.state(sid);if(!alive)return;state.value=next;if(connected.value&&next.epoch!==epoch.value){await disconnect();error.value='本场面试已在其他页面接管，当前麦克风已停止。'}else if(['ended','text'].includes(next.state)){await disconnect();onChange()}else if(next.state==='recovering'){ready.value=false;if(!error.value)error.value=voiceError(next.error_code)}}catch(e){if(e instanceof ApiError&&[401,404,410].includes(e.status)){await disconnect();error.value=e.message}}finally{refreshing=false}}
  async function start(deviceId=''){
    if(busy.value)return;busy.value=true;error.value='';takeover.value=false
    try{
      await stopPreview();await disconnect()
      if(!navigator.mediaDevices?.getUserMedia)throw new Error('请使用支持麦克风的浏览器，通过 localhost 或 HTTPS 打开。')
      const probe=await navigator.mediaDevices.getUserMedia({audio:deviceId?{deviceId:{exact:deviceId}}:true});probe.getTracks().forEach(t=>t.stop())
      if(!alive)return
      connectingKey??=crypto.randomUUID();const ticket=await api.connect(sid,false,connectingKey)
      if(!alive)return
      await join(ticket,deviceId);connectingKey=null
    }catch(e){if(e instanceof ApiError&&e.code==='VOICE_ALREADY_CONNECTED')takeover.value=true;error.value=e instanceof Error?e.message:'语音连接失败';await disconnect()}finally{busy.value=false}
  }
  async function join(ticket:VoiceTicket,deviceId:string){
    epoch.value=ticket.epoch;gate(true);partial.value='';spoken.value='';room=new Room({adaptiveStream:false,dynacast:false,audioCaptureDefaults:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,deviceId:deviceId||undefined}})
    const current=room
    room.on(RoomEvent.TrackSubscribed,subscribed)
    room.on(RoomEvent.TranscriptionReceived,transcribed)
    room.on(RoomEvent.ParticipantDisconnected,participant=>{if(participant.isAgent&&room===current&&!([...current.remoteParticipants.values()].some(p=>p.isAgent&&p.identity!==participant.identity))){void disconnect();error.value='面试官连接已关闭，请重新连接；已确认回答保留。'}})
    room.on(RoomEvent.DataReceived,(payload,participant,_kind,topic)=>{
      if(!alive||room!==current||!participant?.isAgent||topic!=='interviewflow.voice')return
      try{const event=JSON.parse(new TextDecoder().decode(payload));if(event.epoch!==epoch.value)return
        if(event.kind==='ready'){clearTimeout(readinessTimer);ready.value=true;activity.value='listening';error.value=''}
        else if(event.kind==='activity')activity.value=event.activity
        else if(event.kind==='generation'){gate(true);partial.value='';error.value=''}
        else if(event.kind==='transcript')partial.value=event.text
        else if(event.kind==='answer_saved'){partial.value='';void refresh();onChange()}
        else if(event.kind==='delivery'){void refresh();onChange()}
        else if(event.kind==='error'){ready.value=false;gate(false);error.value=voiceError(event.code);void refresh()}
      }catch{/* Ignore malformed control messages. */}
    })
    room.on(RoomEvent.Reconnecting,()=>{ready.value=false;activity.value='connecting';gate(false)})
    room.on(RoomEvent.Reconnected,()=>{void syncRuntime()})
    room.on(RoomEvent.Disconnected,()=>{connected.value=ready.value=false;gate(false);void refresh()})
    await current.connect(ticket.url,ticket.token,{autoSubscribe:true});if(!alive||room!==current){await current.disconnect(true);return}await current.startAudio()
    await current.localParticipant.setMicrophoneEnabled(true)
    if(!alive||room!==current){for(const p of current.localParticipant.audioTrackPublications.values())p.track?.stop();await current.disconnect(true);return}
    connected.value=true;muted.value=false
    readinessTimer=setTimeout(()=>{if(!ready.value&&room===current){error.value='面试官连接超时，请重新连接；已确认的回答保留。';void disconnect()}},20000)
    clearInterval(poll);poll=setInterval(()=>void refresh(),2500);await refresh()
  }
  async function syncRuntime(){
    try{const current=room;const agent=[...(current?.remoteParticipants.values()||[])].find(p=>p.isAgent);if(!current||!agent)throw new Error()
      const answer=JSON.parse(await current.localParticipant.performRpc({destinationIdentity:agent.identity,method:'interviewflow.voice.control',payload:JSON.stringify({command:'status',epoch:epoch.value}),responseTimeout:5000}))
      if(current!==room||answer.epoch!==epoch.value)return
      await refresh();ready.value=answer.state==='active';gate(ready.value);activity.value='listening'
      error.value=ready.value?'连接已恢复，未确认的语音可能需要重说。':voiceError(state.value?.error_code||null)
    }catch{await disconnect();error.value='连接未恢复，请重新连接；已确认回答保留。'}
  }
  async function takeOver(deviceId=''){if(busy.value)return;busy.value=true;error.value='';try{const ticket=await api.connect(sid,true);await disconnect();await join(ticket,deviceId);takeover.value=false;connectingKey=null}catch(e){error.value=e instanceof Error?e.message:'接管失败'}finally{busy.value=false}}
  async function control(command:'interrupt'|'commit'|'flush'){
    if(!room||!ready.value)return
    if(command==='interrupt')gate(false)
    const agent=[...room.remoteParticipants.values()].find(p=>p.isAgent)
    if(!agent){error.value='面试官连接尚未就绪';return}
    try{await room.localParticipant.performRpc({destinationIdentity:agent.identity,method:'interviewflow.voice.control',payload:JSON.stringify({command,epoch:epoch.value}),responseTimeout:8000});if(command==='interrupt')activity.value='listening'}catch{error.value='操作尚未确认，请检查连接；可以暂停后重新连接。';if(command==='flush')throw new Error('当前语音尚未确认保存，请重试或重新连接后检查转录。')}
  }
  async function toggleMute(){if(!room)return;try{if(!muted.value){for(const p of room.localParticipant.audioTrackPublications.values())if(p.track){await room.localParticipant.unpublishTrack(p.track,true);p.track.stop()}muted.value=true}else{await room.localParticipant.setMicrophoneEnabled(true);muted.value=false}}catch{error.value='麦克风切换失败，请检查设备权限'}}
  async function command(name:string){if(busy.value)return;busy.value=true;error.value='';try{if(['pause','finish','text'].includes(name)){gate(false);if(room)for(const p of room.localParticipant.audioTrackPublications.values())if(p.track){await room.localParticipant.unpublishTrack(p.track,true);p.track.stop()}muted.value=true;if(connected.value&&ready.value)await control('flush')}const next=await api.command(sid,epoch.value||state.value?.epoch||0,name);state.value=next;if(['pause','finish','text'].includes(name))await disconnect();else{ready.value=true;gate(true)}onChange()}catch(e){error.value=e instanceof Error?e.message:'操作未完成'}finally{busy.value=false}}
  async function disconnect(){clearTimeout(readinessTimer);clearInterval(poll);poll=undefined;const current=room;room=null;connected.value=ready.value=false;if(current){for(const p of current.localParticipant.audioTrackPublications.values())p.track?.stop();await current.disconnect(true)}for(const audio of audios){audio.pause();audio.remove()}audios.clear()}
  onBeforeUnmount(()=>{alive=false;void stopPreview();void disconnect();state.value=null})
  return{connected,ready,busy,muted,error,activity,status,epoch,state,partial,spoken,volume,checking,takeover,checkDevice,stopPreview,testSpeaker,allowAudio,start,takeOver,control,toggleMute,command,disconnect,refresh}
}

export function voiceError(code:string|null){return ({VOICE_PREVIOUS_OUTCOME_UNKNOWN:'上次回应未确认完成，已保留回答。你可以主动重试或改为文字。',VOICE_SAVE_FAILED:'对话保存暂时异常，已停止继续出题，请恢复连接后再试。',VOICE_INPUT_CHANGED:'个人背景、来源或模型配置已变化，请重新连接。',VOICE_ANSWER_LIMIT:'本段回答过长，请分段回答。',VOICE_ASR_FAILED:'语音识别连接失败，请检查识别模型、WSS地址和密钥后重新连接。',VOICE_TTS_FAILED:'面试官语音合成失败，请检查模型与音色是否匹配；可以改为文字面试。',VOICE_MODEL_REQUEST_FAILED:'实时对话模型请求失败，请检查聊天模型的权限、余额和响应能力。',VOICE_TRANSCRIPT_CORRECTED:'识别文字已修正，当前回应已停止；可重试回应以使用修正后的内容。'} as Record<string,string>)[code||'']||'语音连接或生成未完成，已保存的回答保留；不会自动重试收费请求。'}
