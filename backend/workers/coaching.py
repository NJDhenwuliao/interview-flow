"""Leased adaptive-interview and background-memory activations."""
import json
import logging
import time
from pydantic import ValidationError
from typing import TypedDict
from sqlalchemy import text
from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context
from backend.core.paths import PROMPTS_ROOT
from backend.core.errors import ApiError
from backend.infrastructure.database.coaching_checkpoints import CoachingCheckpointSaver
from backend.modules.memory.schemas import MemoryExtraction
from backend.modules.mock_interviews.schemas import MockTurn, MockPreparation, MockReview, Explanation
from backend.modules.mock_interviews.streaming import speech_prefix, explanation_prefix
from backend.modules.mock_interviews.responses import ResponseError, ReviewOutput, decode, normalize_turn, resolve_review
from backend.modules.personalization.service import INSTRUCTION
from backend.modules.practice.criteria import PracticeOutput, assess_result

logger=logging.getLogger('interviewflow.coaching')
SCHEMAS={'memory':MemoryExtraction,'mock_prepare':MockPreparation,'mock_turn':MockTurn,'mock_review':MockReview,'mock_explain':Explanation}
SCHEMAS['practice_assess'] = PracticeOutput


class State(TypedDict):
    job_id: str
    called: bool


def process_one(engine,gateway,lane='live'):
    def rpc(sql,params):
        with engine.begin() as c:
            c.execute(text("SET LOCAL statement_timeout='10s'"))
            return c.scalar(text(sql),params)
    job=rpc('SELECT app.coaching_claim(:lane)',{'lane':lane})
    if not job:return False
    if job.get('skipped'):return True
    jid,lease=job['id'],job['lease']

    def publish(_state):
        fn={'memory':'memory_publish','practice_assess':'practice_publish'}.get(job['kind'],'mock_publish')
        rpc(f'SELECT app.{fn}(:id,:lease)',{'id':jid,'lease':lease})
        return {'job_id':str(jid),'called':True}

    def call(_state):
        request=rpc('SELECT app.coaching_start(:id,:lease)',{'id':jid,'lease':lease})
        if not request:return {'job_id':str(jid),'called':True}
        kind=request['kind'];schema=SCHEMAS[kind]
        content='';last=0.;sent=''
        def delta(value):
            nonlocal content,last,sent
            content+=value
            if kind not in ('mock_turn','mock_prepare','mock_explain'):return
            now=time.monotonic()
            if now-last<0.5:return
            output=(explanation_prefix(content) if kind=='mock_explain' else speech_prefix(content,request['payload']['allowed_actions']))
            if output and output!=sent:
                function='mock_learning_progress' if kind=='mock_explain' else 'mock_progress'
                try:rpc(f'SELECT app.{function}(:id,:lease,:text)',{'id':jid,'lease':lease,'text':output})
                except Exception:logger.warning('mock_progress_unavailable job=%s',jid)
                last,sent=now,output
        usage={};result=None;error=None
        try:
            version='v3' if kind in ('mock_prepare','mock_turn','mock_review') else 'v1'
            prompt=PROMPTS_ROOT.joinpath(kind+'_'+version+'.txt').read_text(encoding='utf-8')
            data=request['payload'] if kind=='practice_assess' else {**request['payload'],'personalization':request['personalization']}
            wire_schema=(ReviewOutput if kind=='mock_review' else schema).model_json_schema()
            if kind in ('mock_prepare','mock_turn'):
                wire_schema['$defs']['TurnControl']['properties']['action']['enum']=request['payload']['allowed_actions']
            raw,usage=gateway.call(request['config'],[
                {'role':'system','content':prompt+INSTRUCTION+'\nJSON Schema:\n'+json.dumps(wire_schema,ensure_ascii=False)},
                {'role':'user','content':json.dumps(data,ensure_ascii=False)}],
                max_output_tokens=16384 if kind=='mock_review' else 6000,timeout_seconds=150 if kind!='memory' else 90,
                on_delta=delta if kind in ('mock_prepare','mock_turn','mock_explain') else None)
            normalized=decode(raw)
            if kind in ('mock_prepare','mock_turn'):normalized=normalize_turn(normalized,request['payload'])
            elif kind=='mock_review':normalized=resolve_review(normalized,request['payload'])
            if kind=='practice_assess':
                result=assess_result(normalized, request['payload'])
            else:
                value=schema.model_validate(normalized)
                if kind=='memory':value.validate_sources(request['payload']['sources'])
                elif kind in ('mock_prepare','mock_turn','mock_review'):value.validate_payload(request['payload'])
                result=value.model_dump(mode='json')
        except ApiError as exc:error=exc.code;usage=getattr(exc,'usage',usage)
        except ResponseError as exc:error=exc.code
        except ValidationError as exc:
            error='COACHING_INVALID_FIELDS'
            # Never retain validation messages, raw inputs, dynamic keys or private text.
            usage={**usage,'validation_error_count':min(exc.error_count(),100)}
        except (ValueError,TypeError,KeyError) as exc:
            error={
                'Action outside current envelope':'COACHING_INVALID_ACTION',
                'Question outside source bundle':'COACHING_INVALID_SOURCE',
                'Invalid review quote':'COACHING_INVALID_EVIDENCE',
                'Repeated question':'COACHING_REPEATED_QUESTION',
            }.get(str(exc),'COACHING_INVALID_RESPONSE')
        except Exception:error='MODEL_OUTCOME_UNKNOWN'
        if error:logger.warning('coaching_model_failed kind=%s code=%s job=%s',kind,error,jid)
        rpc('SELECT app.coaching_finish(:id,:lease,CAST(:result AS jsonb),CAST(:usage AS jsonb),:error)',{
            'id':jid,'lease':lease,'result':json.dumps(result,ensure_ascii=False) if result is not None else None,'usage':json.dumps(usage),'error':error})
        return {'job_id':str(jid),'called':True}

    # Saved model results are publishable after a process failure without another call.
    if job.get('publish_only'):
        publish({})
        rpc('SELECT app.coaching_release_saved(:id,:lease)',{'id':jid,'lease':lease})
        return True
    saver=CoachingCheckpointSaver(engine,jid,lease,str(jid))
    builder=StateGraph(State)
    builder.add_node('call',call);builder.add_node('publish',publish)
    builder.add_edge(START,'call');builder.add_edge('call','publish');builder.add_edge('publish',END)
    graph=builder.compile(checkpointer=saver)
    config={'configurable':{'thread_id':str(jid)},'callbacks':[],'recursion_limit':5}
    with tracing_context(enabled=False):
        previous=graph.get_state(config)
        graph.invoke(None if previous.next else {'job_id':str(jid),'called':False},config,durability='sync')
    rpc('SELECT app.coaching_release_saved(:id,:lease)',{'id':jid,'lease':lease})
    return True
