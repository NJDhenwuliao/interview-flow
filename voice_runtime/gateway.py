"""Small, DNS-pinned async chat stream with explicit cancellation and no retries."""
import asyncio
import json
import time
import httpx
from backend.core.errors import ApiError
from backend.infrastructure.models.openai_compatible import endpoint, pinned_request


class AsyncChatGateway:
    def __init__(self,vault,transport=None):
        self.vault,self.transport=vault,transport
    async def stream(self,config,messages,usage):
        url=endpoint(config.get('base_url') or 'https://api.deepseek.com','chat/completions')
        target,headers,extensions=await asyncio.to_thread(pinned_request,url,self.transport)
        key=self.vault.decrypt(config['key_ciphertext'])
        payload={'model':config['model'],'messages':messages,'stream':True,'max_tokens':1000,'temperature':0.65}
        if config.get('json_mode',True):payload['response_format']={'type':'json_object'}
        started=time.monotonic();received=0;content=False;finish=None
        try:
            async with asyncio.timeout(35):
                async with httpx.AsyncClient(timeout=httpx.Timeout(8,connect=5),trust_env=False,follow_redirects=False,transport=self.transport) as client:
                    async with client.stream('POST',target,headers={**headers,'Authorization':'Bearer '+key},extensions=extensions,json=payload) as response:
                        if response.status_code!=200:
                            raise ApiError(502,'VOICE_MODEL_REQUEST_FAILED','实时对话模型请求失败')
                        if 'application/json' in response.headers.get('content-type',''):
                            body=bytearray()
                            async for chunk in response.aiter_bytes():
                                body.extend(chunk)
                                if len(body)>65536:raise ValueError()
                            data=json.loads(body);choice=data['choices'][0]
                            if choice.get('finish_reason') not in (None,'stop'):raise ValueError()
                            text=choice['message']['content']
                            if not isinstance(text,str):raise ValueError()
                            measured=data.get('usage',{})
                            usage.update({k:v for k,v in measured.items() if k in ('prompt_tokens','completion_tokens','total_tokens') and type(v) is int and v>=0})
                            yield text;return
                        async for line in response.aiter_lines():
                            received+=len(line.encode())
                            if received>512000 or len(line)>65536:raise ValueError()
                            if not content and time.monotonic()-started>10:raise TimeoutError()
                            if not line.startswith('data:'):continue
                            raw=line[5:].strip()
                            if raw=='[DONE]':break
                            data=json.loads(raw)
                            measured=data.get('usage',{})
                            usage.update({k:v for k,v in measured.items() if k in ('prompt_tokens','completion_tokens','total_tokens') and type(v) is int and v>=0})
                            choice=(data.get('choices') or [{}])[0]
                            finish=choice.get('finish_reason') or finish
                            delta=choice.get('delta',{}).get('content')
                            if isinstance(delta,str) and delta:
                                if not content:usage['first_token_ms']=int((time.monotonic()-started)*1000)
                                content=True;yield delta
                        if not content or finish!='stop':raise ValueError()
        except asyncio.CancelledError:raise
        except ApiError:raise
        except (TimeoutError,httpx.HTTPError):
            raise ApiError(504,'VOICE_MODEL_OUTCOME_UNKNOWN','实时模型连接超时或中断，回答保留，不会自动重试') from None
        except (ValueError,KeyError,TypeError,IndexError):
            raise ApiError(502,'VOICE_MODEL_INVALID_RESPONSE','实时模型返回格式不符合要求') from None
        finally:usage['latency_ms']=int((time.monotonic()-started)*1000)
