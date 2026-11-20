import json
from sqlalchemy import text
from backend.core.errors import ApiError
from backend.core.paths import PROMPTS_ROOT
from backend.modules.profile.schemas import ResumeResult
from backend.modules.profile.resume_text import skills_original


def process_one(engine, gateway, storage):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        job = c.scalar(text('SELECT app.claim_resume()'))
    if not job:
        return False
    if job.get('skipped'):
        return True
    result, usage, error = None, {}, None
    try:
        if job['stage'] == 'ocr':
            tiles = (storage.ocr_image(job['object_key']) if job['config'].get('recognition_mode','multimodal') != 'multimodal'
                     else storage.tiles(job['object_key']))
            recognized, usage = gateway.transcribe(job['config'], tiles)
            result = recognized.model_dump(mode='json')
        else:
            source = '\n\n'.join(job['texts'])
            if len(source) > 40000:
                raise ApiError(422,'RESUME_TEXT_LIMIT','简历文字超过40000字符，请分批整理')
            prompt = PROMPTS_ROOT.joinpath('resume_v2.txt').read_text(encoding='utf-8')
            raw, usage = gateway.call(job['config'],[
                {'role':'system','content':prompt+'\nJSON Schema:\n'+json.dumps(ResumeResult.model_json_schema(),ensure_ascii=False)},
                {'role':'user','content':json.dumps({'resume_text':source},ensure_ascii=False)}],max_output_tokens=6000)
            parsed = ResumeResult.model_validate_json(raw)
            original = skills_original(source)
            if original:
                parsed.data = type(parsed.data).model_validate({**parsed.data.model_dump(),'technical_stack':original[:4000]})
                if len(original)>4000 and len(parsed.warnings)<10:
                    parsed.warnings.append('技术栈原文超过4000字符，请核对并手动保留重要原句。')
            result = parsed.model_dump(mode='json')
    except ApiError as exc:
        error, usage = exc.code, getattr(exc,'usage',usage)
    except (ValueError, TypeError):
        error = 'RESUME_INVALID_RESPONSE'
    except Exception:
        error = 'RESUME_OUTCOME_UNKNOWN'
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        c.scalar(text('SELECT app.finish_resume(:id,:lease,CAST(:r AS jsonb),CAST(:u AS jsonb),:e)'),{
            'id':job['id'],'lease':job['lease'],'r':json.dumps(result,ensure_ascii=False) if result is not None else None,
            'u':json.dumps(usage),'e':error})
    return True
