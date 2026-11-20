"""A bounded study activation; paid calls never repeat after an uncertain outcome."""
import json
import logging
import time
from backend.core.paths import PROMPTS_ROOT

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.study.schemas import StudyResult
from backend.modules.personalization.service import INSTRUCTION

logger = logging.getLogger("interviewflow.study")


def completed_sections(content):
    marker = content.find('"sections"')
    if marker < 0:
        return []
    start = content.find('[', marker)
    if start < 0:
        return []
    found, object_start, depth, in_string, escaped = [], None, 0, False, False
    for index in range(start + 1, len(content)):
        char = content[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == '{':
            if depth == 0:
                object_start = index
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0 and object_start is not None:
                try:
                    value = json.loads(content[object_start:index + 1])
                    if isinstance(value, dict) and isinstance(value.get("title"), str) and isinstance(value.get("body"), str):
                        found.append(value)
                except (ValueError, TypeError):
                    pass
                object_start = None
        elif char == ']' and depth == 0:
            break
    return found


def partial_string(value):
    """Decode a JSON string prefix without displaying raw JSON or half escapes."""
    if not value.startswith('"'):
        return ""
    escaped = False
    for i in range(1, len(value)):
        ch = value[i]
        if ch == '"' and not escaped:
            return json.loads(value[:i+1])
        escaped = ch == '\\' and not escaped
    tail = value[1:]
    # A partial Unicode/escape sequence is at most six characters long.
    for trim in range(min(6, len(tail))+1):
        try:
            decoded = json.loads('"' + (tail[:-trim] if trim else tail) + '"')
            return decoded.encode('utf-8', errors='ignore').decode('utf-8')
        except ValueError:
            pass
    return ""


def streaming_sections(content):
    """Read only section title/body values, including an unfinished JSON string.

    Scan string boundaries so JSON examples inside a body cannot be mistaken
    for fields. Nested evidence and root metadata never become answer text.
    """
    output, depth, index = [], 0, 0
    sections, awaiting_sections, field = False, False, None
    while index < len(content):
        char = content[index]
        if char == '"':
            end, escaped = index + 1, False
            while end < len(content):
                current = content[end]
                if current == '"' and not escaped:
                    break
                escaped = current == '\\' and not escaped
                end += 1
            complete = end < len(content)
            lookahead = end + 1
            while lookahead < len(content) and content[lookahead].isspace():
                lookahead += 1
            is_key = complete and lookahead < len(content) and content[lookahead] == ':'
            try:
                value = partial_string(content[index:end + 1])
            except ValueError:
                return '\n\n'.join(output)
            if is_key:
                if depth == 1:
                    awaiting_sections = value == 'sections'
                elif sections and depth == 3:
                    field = value if value in ('title', 'body') else None
            elif sections and depth == 3 and field:
                if value:
                    output.append(('## ' if field == 'title' else '') + value)
                field = None
            index = end + 1
            continue
        if char in '{[':
            depth += 1
            if char == '[' and depth == 2 and awaiting_sections:
                sections = True
                awaiting_sections = False
        elif char in '}]':
            if char == ']' and depth == 2 and sections:
                break
            depth -= 1
            field = None
        elif char == ',':
            field = None
        index += 1
    return '\n\n'.join(output)


def process_one(engine, gateway):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        c.execute(text("SELECT app.study_sweep()"))
        job = c.scalar(text("SELECT app.claim_study()"))
    if not job:
        return False
    if job.get("skipped"):
        return True
    if job.get("publish_only"):
        with engine.begin() as c:
            c.execute(text("SELECT app.publish_study(:id)"), {"id": job["id"]})
        return True
    with engine.begin() as c:
        request = c.scalar(text("SELECT app.mark_study_started(:id,:lease)"),
                           {"id": job["id"], "lease": job["lease_token"]})
    if not request:
        return True
    result, usage, error = None, {}, None
    streamed = {"content": "", "summary": "", "sent": "", "last": 0.0, "summary_rejected": False}

    def publish_progress():
        now = time.monotonic()
        if now - streamed["last"] < 0.25:
            return
        output = streaming_sections(streamed["content"])
        envelope = json.dumps({"text": output[:7500], "reasoning_summary": streamed["summary"][:1500]}, ensure_ascii=False)
        if envelope == streamed["sent"]:
            return
        # JSON escaping can expand a body; keep the existing DB progress bound.
        while len(envelope) > 10000:
            output = output[:len(output)//2]
            envelope = json.dumps({"text": output, "reasoning_summary": streamed["summary"][:1000]}, ensure_ascii=False)
        try:
            with engine.begin() as c:
                accepted = c.scalar(text("SELECT app.study_progress(:id,:lease,:output)"), {
                    "id": job["id"], "lease": job["lease_token"], "output": envelope,
                })
            if accepted:
                streamed["sent"], streamed["last"] = envelope, now
        except Exception:
            # Progress delivery is best-effort; it must not interrupt a paid model stream.
            logger.warning("study_progress_unavailable job=%s", job["id"])

    def publish_delta(delta):
        streamed["content"] += delta
        publish_progress()

    def publish_summary(delta):
        if streamed["summary_rejected"]:
            return
        streamed["summary"] = (streamed["summary"] + delta)[:1500]
        # Some compatible providers incorrectly duplicate structured final output
        # into reasoning_summary. Never render that payload as thinking.
        if streamed["summary"].lstrip().startswith(('{', '[', '```')):
            streamed["summary"] = ''
            streamed["summary_rejected"] = True
        publish_progress()

    try:
        prompt_name = "study_v2.txt" if request.get("prompt_version") == "study_v2" else "study_v1.txt"
        prompt = PROMPTS_ROOT.joinpath(prompt_name).read_text(encoding="utf-8")
        content, usage = gateway.call(request, [
            {"role": "system", "content": prompt + INSTRUCTION + "\nJSON Schema:\n" + json.dumps(StudyResult.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps({**request["context"], 'personalization': request.get('personalization') or {}}, ensure_ascii=False)},
        ], max_output_tokens=4000, on_delta=publish_delta, on_reasoning_summary=publish_summary)
        response = StudyResult.model_validate_json(content)
        response.validate_evidence(request["mode"], {e["label"] for e in request["context"]["evidence"]})
        result = response.model_dump(mode="json")
    except ApiError as exc:
        error, usage = exc.code, getattr(exc, "usage", usage)
    except ValueError:
        error = "STUDY_INVALID"
    except Exception:
        error = "STUDY_INTERNAL_ERROR"
    # Result persistence and publication are separate recoverable transactions.
    with engine.begin() as c:
        accepted = c.scalar(text("SELECT app.finish_study(:id,:lease,CAST(:r AS jsonb),CAST(:u AS jsonb),:e)"), {
            "id": job["id"], "lease": job["lease_token"],
            "r": json.dumps(result, ensure_ascii=False) if result is not None else None,
            "u": json.dumps(usage), "e": error,
        })
    if accepted and result is not None:
        with engine.begin() as c:
            c.execute(text("SELECT app.publish_study(:id)"), {"id": job["id"]})
    logger.info("study_finished job=%s accepted=%s error=%s", job["id"], accepted, error or "none")
    return True
