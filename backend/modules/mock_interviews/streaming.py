"""Decode only root control and utterance; nested examples never become UI text."""
import json
from backend.modules.study.runtime import partial_string
from backend.modules.mock_interviews.schemas import TurnControl


def speech_prefix(raw: str, allowed: list[str]) -> str:
    decoder=json.JSONDecoder()
    index=0
    while index<len(raw) and raw[index].isspace():index+=1
    if index>=len(raw) or raw[index]!='{':return ''
    index+=1;control=None;speech=''
    while index<len(raw):
        while index<len(raw) and raw[index] in ' \n\r\t,':index+=1
        try:key,end=decoder.raw_decode(raw,index)
        except ValueError:break
        if not isinstance(key,str):break
        index=end
        while index<len(raw) and raw[index].isspace():index+=1
        if index>=len(raw) or raw[index]!=':':break
        index+=1
        while index<len(raw) and raw[index].isspace():index+=1
        if key=='utterance':speech=partial_string(raw[index:])
        try:value,end=decoder.raw_decode(raw,index)
        except ValueError:break
        if key=='control':
            try:control=TurnControl.model_validate(value)
            except ValueError:return ''
        index=end
    return speech[:2500] if control and control.action in allowed else ''


def explanation_prefix(raw: str) -> str:
    """Read only root body, excluding nested examples and private annotations."""
    decoder=json.JSONDecoder();index=0
    while index<len(raw) and raw[index].isspace():index+=1
    if index>=len(raw) or raw[index]!='{':return ''
    index+=1
    while index<len(raw):
        while index<len(raw) and raw[index] in ' \n\r\t,':index+=1
        try:key,end=decoder.raw_decode(raw,index)
        except ValueError:return ''
        index=end
        while index<len(raw) and raw[index].isspace():index+=1
        if index>=len(raw) or raw[index]!=':':return ''
        index+=1
        while index<len(raw) and raw[index].isspace():index+=1
        if key=='body':return partial_string(raw[index:])[:14000]
        try:_,index=decoder.raw_decode(raw,index)
        except ValueError:return ''
    return ''
