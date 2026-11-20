"""Control-first JSON decoder. Never speak an unvalidated control header."""
import json
import re
from pydantic import Field
from backend.core.schemas import InputModel
from backend.modules.mock_interviews.schemas import TurnControl


class VoiceOutput(InputModel):
    control:TurnControl
    utterance:str=Field(min_length=1,max_length=700)


def unique_pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate field')
        result[key]=value
    return result


class VoiceDecoder:
    def __init__(self,allowed):
        self.buffer='';self.control=None;self.spoken='';self.allowed=allowed
    def feed(self,delta):
        self.buffer+=delta
        if len(self.buffer)>8000:raise ValueError('Voice response limit')
        head=re.match(r'^\s*\{\s*"control"\s*:\s*',self.buffer)
        if not head:
            if len(self.buffer)>40:raise ValueError('Control must precede speech')
            return ''
        try:
            control,end=json.JSONDecoder(object_pairs_hook=unique_pairs).raw_decode(self.buffer,head.end())
        except json.JSONDecodeError:return ''
        parsed=TurnControl.model_validate(control)
        if parsed.action not in self.allowed or parsed.source_mode!='generated' or parsed.source_ids:
            raise ValueError('Invalid voice action')
        if self.control is not None and self.control!=parsed.model_dump(mode='json'):raise ValueError('Control changed')
        self.control=parsed.model_dump(mode='json')
        tail=self.buffer[end:]
        match=re.match(r'\s*,\s*"utterance"\s*:\s*"',tail)
        if not match:return ''
        value='';escaped=False
        # Decode only complete JSON characters; an unfinished escape is never spoken.
        for char in tail[match.end():]:
            if char=='"' and not escaped:break
            value+=char
            if char=='\\':escaped=not escaped
            else:escaped=False
        try:decoded=json.loads('"'+value+'"')
        except json.JSONDecodeError:return ''
        if len(decoded)>700:raise ValueError('Voice utterance limit')
        ends=list(re.finditer(r'[。！？!?；;]\s*',decoded))
        safe=decoded[:ends[-1].end()] if ends else ''
        if not safe.startswith(self.spoken):raise ValueError('Speech changed')
        fresh=safe[len(self.spoken):];self.spoken=safe
        return fresh
    def finish(self):
        value=VoiceOutput.model_validate(json.loads(self.buffer,object_pairs_hook=unique_pairs))
        if value.control.model_dump(mode='json')!=self.control or value.control.action not in self.allowed:raise ValueError('Control changed')
        if not value.utterance.startswith(self.spoken):raise ValueError('Speech changed')
        tail=value.utterance[len(self.spoken):];self.spoken=value.utterance
        return tail


def confirmed_prefix(generated,reported,interrupted):
    """SDK interrupted text is estimated: retain whole sentences conservatively."""
    if not isinstance(reported,str) or not generated.startswith(reported):return ''
    if not interrupted:return generated if reported==generated else ''
    ends=list(re.finditer(r'[。！？!?；;]',reported))
    return reported[:ends[-1].end()] if ends else ''
