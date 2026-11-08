"""Private learning queries and fixed database command boundary."""
import json
from uuid import UUID, uuid5, NAMESPACE_URL

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.core.errors import ApiError
from backend.modules.learning.schemas import ReviewCreate
from backend.modules.library.service import QUESTION, filter_evidence, get_question
from backend.modules.answers.service import ANSWER, answer_detail
from backend.modules.references.service import digest
from backend.modules.sources.service import lock_workspace

ERRORS = {
    "AUTH_REQUIRED": (401, "请先登录"),
    "RESOURCE_NOT_FOUND": (404, "记录不存在或不可访问"),
    "RESOURCE_GONE": (410, "记录已删除"),
    "QUESTION_UNAVAILABLE": (410, "题目来源已失效或不可访问"),
    "ANSWER_UNAVAILABLE": (409, "无有效参考答案，请重新选择或确认仅保存自报结果"),
    "ANSWER_SELECTION_REQUIRED": (409, "有多个有效采用答案，请选择本次参考版本"),
    "VERSION_CONFLICT": (409, "记录已变化，请保留草稿并重新读取"),
    "IDEMPOTENCY_CONFLICT": (409, "请求标识已用于不同操作或内容"),
    "REVIEW_CONTEXT_CHANGED": (409, "题目或排期已变化，请确认新版并重新开始"),
    "REVIEW_NOT_ACTIVE": (409, "本轮复习已结束、暂停或取消"),
    "REVIEW_EXPIRED": (409, "本次复习已过期，请重新开始"),
    "NOTE_LIMIT": (409, "每题最多50条笔记，个人最多2000条"),
    "SOURCE_LIMIT": (409, "每轮最多关联10条面试来源"),
    "INTERVIEW_SOURCE_UNAVAILABLE": (409, "只能关联已结束面试中的当前有效题目和可见评价"),
    "MERGE_LEARNING_CONTEXT_CHANGED": (409, "学习记录已变化，请重新预览归并"),
    "MERGE_LEARNING_CONFIRMATION_REQUIRED": (409, "归并将使答案笔记关联失效，请明确确认"),
    "INVALID_DATE": (422, "日期请选择明天至未来365天内；今天使用立即"),
    "INVALID_INPUT": (422, "输入不符合要求"),
    "SOURCE_UNAVAILABLE": (410, "助手笔记来源已不可用"),
}


def call(c, sql, params=None):
    try:
        return c.scalar(text(sql), params or {})
    except DBAPIError as exc:
        # Never echo SQL details, body, identifiers or database diagnostics.
        code = getattr(getattr(exc.orig, "diag", None), "message_primary", "")
        if code in ERRORS:
            status, message = ERRORS[code]
            raise ApiError(status, code, message) from None
        raise


def command(c, operation, resource, payload, key):
    value = payload.model_dump(mode="json") if hasattr(payload, "model_dump") else payload
    return call(c, "SELECT app.learning_write(:op,:id,CAST(:p AS jsonb),:key,:hash)",
                {"op": operation, "id": resource, "p": json.dumps(value),
                 "key": key, "hash": digest([operation, str(resource), value])})


def scope(filters):
    """Shared same-occurrence filtering, identical to the library semantics."""
    params = filters.model_dump()
    params["search"] = "%" + filters.search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    conditions = []
    for name in ("company_id", "role_id", "employment", "recruitment"):
        if params[name] is not None:
            conditions.append(f"e.{name}=:{name}")
    if filters.origin:
        conditions.append("e.question_origin=:origin")
    if filters.demo is not None:
        conditions.append("e.is_demo=:demo")
    qwhere = " AND v.title ILIKE :search ESCAPE '\\'"
    if filters.kind:
        qwhere += " AND v.question_kind=:kind"
    if filters.topic:
        qwhere += " AND :topic=ANY(v.topic_labels)"
    return f"""WITH evidence AS ({filter_evidence(filters)}), visible AS MATERIALIZED ({QUESTION}{qwhere}
      AND EXISTS(SELECT 1 FROM evidence e WHERE e.question_id=q.id AND {' AND '.join(conditions) or 'true'}))""", params


def state(c, qid):
    q = get_question(c, qid)
    value = c.execute(text("""SELECT is_favorite,self_assessment,self_assessment_question_version_id,
      row_version,last_studied_at FROM app.user_question_states WHERE question_id=:q"""), {"q": qid}).mappings().first()
    result = dict(value) if value else {"is_favorite": False, "self_assessment": "unstudied",
                                      "row_version": 0, "last_studied_at": None,
                                      "self_assessment_question_version_id": None}
    result["question_id"] = q["id"]
    result["question_version_id"] = q["question_version_id"]
    result["self_assessment_stale"] = bool(result["self_assessment_question_version_id"] and
        result["self_assessment_question_version_id"] != q["question_version_id"])
    result["review"] = review_row(c, question_id=qid)
    return result


def review_row(c, rid=None, question_id=None):
    where = "t.id=:id" if rid else "t.question_id=:id AND t.status IN ('pending','paused')"
    row = c.execute(text(f"""SELECT t.*,v.title,v.question_kind,v.topic_labels,
      q.current_version_id AS current_question_version_id,
      (t.question_version_id<>q.current_version_id) AS needs_reconfirmation
      FROM app.review_tasks t JOIN app.questions q ON q.id=t.question_id
      JOIN app.question_versions v ON v.id=q.current_version_id WHERE {where}"""),
      {"id": rid or question_id}).mappings().first()
    if not row:
        return None
    result = dict(row)
    result["links"] = [dict(r) for r in c.execute(text("""SELECT session_id,item_id,assessment_id
      FROM app.learning_interview_links WHERE review_task_id=:id ORDER BY created_at,id LIMIT 10"""),
      {"id": row["id"]}).mappings()]
    return result


class LearningService:
    def __init__(self, db):
        self.db = db

    def state(self, token, qid):
        with self.db.authenticated(token) as (c, _):
            return state(c, qid)

    def selection(self, token, filters, tab, view):
        cte, params = scope(filters)
        with self.db.authenticated(token) as (c, who):
            if tab == 'favorites':
                source = "JOIN app.user_question_states s ON s.question_id=v.id WHERE s.is_favorite"
            else:
                conditions = {
                    'due': "t.status='pending' AND t.due_at<=now() AND t.question_version_id=v.question_version_id",
                    'today': "t.status='pending' AND t.due_at>now() AND t.due_at<((now() AT TIME ZONE :tz)::date+1)::timestamp AT TIME ZONE :tz AND t.question_version_id=v.question_version_id",
                    'future': "t.status='pending' AND t.due_at>now() AND t.question_version_id=v.question_version_id",
                    'paused': "t.status='paused'",
                    'blocked': "t.status IN ('pending','paused') AND t.question_version_id<>v.question_version_id",
                }
                params['tz'] = c.scalar(text('SELECT timezone FROM app.app_users WHERE id=:id'), {'id':who['user_id']})
                source = "JOIN app.review_tasks t ON t.question_id=v.id WHERE " + conditions[view]
            ids = list(c.scalars(text(cte+f" SELECT DISTINCT v.id FROM visible v {source} ORDER BY v.id LIMIT 201"), params))
            return {'ids': ids[:200], 'has_more':len(ids)>200}

    def write(self, token, operation, resource, payload, key):
        with self.db.authenticated(token) as (c, _):
            receipt = command(c, operation, resource, payload, key)
            return self._receipt(c, receipt)

    def _receipt(self, c, receipt):
        result = {"receipt": receipt}
        if receipt["operation"].startswith("remove_"):
            return result
        if receipt.get("note_id"):
            result["note"] = self._note(c, receipt["note_id"])
        if receipt.get("review_task_id"):
            result["review"] = review_row(c, receipt["review_task_id"])
        if receipt.get("review_attempt_id"):
            result["attempt"] = self._attempt(c, receipt["review_attempt_id"])
        result["state"] = state(c, receipt["question_id"])
        result["learning_revision"] = c.scalar(text("SELECT learning_revision FROM app.workspaces"))
        return result

    def receipt(self, token, key):
        with self.db.authenticated(token) as (c, _):
            r = c.execute(text("""SELECT operation,question_id,note_id,review_task_id,review_attempt_id,
              primary_event_id,request_key FROM app.learning_commands WHERE request_key=:key"""), {"key": key}).mappings().first()
            if not r:
                raise ApiError(404, "RESOURCE_NOT_FOUND", "尚未找到提交收据")
            # Minimal receipt is usable even when source visibility has changed.
            return dict(r)

    def overview(self, token, filters):
        cte, params = scope(filters)
        with self.db.authenticated(token) as (c, who):
            result = dict(c.execute(text(cte + """, times AS (SELECT u.timezone,
              date_trunc('day',now() AT TIME ZONE u.timezone) AT TIME ZONE u.timezone AS start_at,
              (date_trunc('day',now() AT TIME ZONE u.timezone)+interval '1 day') AT TIME ZONE u.timezone AS end_at
              FROM app.app_users u WHERE u.id=:u), tasks AS (
                SELECT t.* FROM app.review_tasks t JOIN visible v ON v.id=t.question_id
                WHERE t.status='pending' AND t.question_version_id=v.question_version_id)
              SELECT now() AS server_now,(SELECT timezone FROM times) AS timezone,
              (SELECT learning_revision FROM app.workspaces) AS learning_revision,
              (SELECT count(*) FROM tasks WHERE due_at<=now()) AS due,
              (SELECT count(*) FROM tasks WHERE due_at<(SELECT start_at FROM times)) AS overdue,
              (SELECT count(*) FROM tasks WHERE due_at>now() AND due_at<(SELECT end_at FROM times)) AS later_today,
              (SELECT min(due_at) FROM tasks WHERE due_at>now()) AS next_due_at,
              (SELECT count(*) FROM app.user_question_states s JOIN visible v ON v.id=s.question_id WHERE s.is_favorite) AS favorites,
              (SELECT count(*) FROM app.study_events e JOIN visible v ON v.id=e.question_id
                WHERE e.event_kind='review_completed' AND e.received_at>=(SELECT start_at FROM times)
                AND e.received_at<(SELECT end_at FROM times)) AS completed_today,
              (SELECT count(DISTINCT e.question_id) FROM app.study_events e JOIN visible v ON v.id=e.question_id
                WHERE e.event_kind='review_completed' AND e.received_at>=(SELECT start_at FROM times)
                AND e.received_at<(SELECT end_at FROM times)) AS completed_questions_today"""),
              {**params, "u": who["user_id"]}).mappings().one())
            return result

    def questions(self, token, filters, tab="favorites"):
        cte, params = scope(filters)
        condition = "s.is_favorite" if tab == "favorites" else "true"
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text(cte + f""" SELECT v.*,s.is_favorite,s.self_assessment,s.last_studied_at
              FROM visible v JOIN app.user_question_states s ON s.question_id=v.id WHERE {condition}
              ORDER BY s.updated_at DESC,v.id LIMIT 21 OFFSET :offset"""),
              {**params, "offset": (filters.page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": filters.page}

    def notes(self, token, filters, qid=None):
        cte, params = scope(filters)
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text(cte + """ SELECT n.id,n.question_id,n.question_version_id,
              n.answer_version_id,n.note_kind,n.source_study_message_id,n.source_mode,n.body_markdown AS body,n.row_version,n.updated_at,
              v.title,(n.question_version_id IS NULL OR n.question_version_id<>v.question_version_id) AS stale
              FROM app.learning_notes n JOIN visible v ON v.id=n.question_id
              WHERE (CAST(:q AS uuid) IS NULL OR n.question_id=CAST(:q AS uuid))
              ORDER BY n.updated_at DESC,n.id LIMIT 21 OFFSET :offset"""),
              {**params, "q": str(qid) if qid else None, "offset": (filters.page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": filters.page}

    def _note(self, c, nid):
        r = c.execute(text("""SELECT id,question_id,question_version_id,body_markdown AS body,
          row_version,answer_version_id,note_kind,source_study_message_id,source_mode FROM app.learning_notes WHERE id=:id"""), {"id": nid}).mappings().first()
        return dict(r) if r else None

    def note(self, token, nid):
        with self.db.authenticated(token) as (c, _):
            result = self._note(c, nid)
            if result is None:
                raise ApiError(404, "RESOURCE_NOT_FOUND", "笔记不存在或关联已失效")
            return result

    def reviews(self, token, filters, view):
        cte, params = scope(filters)
        conditions = {
            "due": "t.status='pending' AND t.due_at<=now() AND t.question_version_id=v.question_version_id",
            "today": """t.status='pending' AND t.due_at>now() AND t.due_at<
              ((now() AT TIME ZONE :tz)::date+1)::timestamp AT TIME ZONE :tz AND t.question_version_id=v.question_version_id""",
            "future": "t.status='pending' AND t.due_at>now() AND t.question_version_id=v.question_version_id",
            "paused": "t.status='paused'",
            "blocked": "t.status IN ('pending','paused') AND t.question_version_id<>v.question_version_id",
        }
        with self.db.authenticated(token) as (c, who):
            timezone = c.scalar(text("SELECT timezone FROM app.app_users WHERE id=:u"), {"u": who["user_id"]})
            rows = c.execute(text(cte + f""" SELECT t.*,v.title,v.topic_labels,v.question_kind,
              COALESCE(s.self_assessment,'unstudied') AS self_assessment,
              last_recall.recall_grade AS last_recall_grade,last_recall.used_hint AS last_used_hint,
              last_recall.received_at AS last_reviewed_at,
              v.question_version_id AS current_question_version_id,
              t.question_version_id<>v.question_version_id AS needs_reconfirmation
              FROM app.review_tasks t JOIN visible v ON v.id=t.question_id
              LEFT JOIN app.user_question_states s ON s.question_id=t.question_id
              LEFT JOIN LATERAL (SELECT e.recall_grade,e.used_hint,e.received_at FROM app.study_events e
                WHERE e.question_id=t.question_id AND e.event_kind='review_completed'
                ORDER BY e.event_sequence DESC LIMIT 1) last_recall ON true
              WHERE {conditions[view]}
              ORDER BY t.due_at,t.id LIMIT 21 OFFSET :offset"""),
              {**params, "tz": timezone, "offset": (filters.page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": filters.page}

    def events(self, token, before=None):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text("""SELECT e.id,e.event_sequence,e.event_kind,e.question_id,e.question_version_id,
              e.recall_grade,e.used_hint,e.received_at,e.details,v.title
              FROM app.study_events e JOIN app.questions q ON q.id=e.question_id
              JOIN app.question_versions v ON v.id=q.current_version_id
              WHERE (CAST(:before AS bigint) IS NULL OR e.event_sequence<CAST(:before AS bigint))
              ORDER BY e.event_sequence DESC LIMIT 21"""), {"before": before}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20,
                    "next_cursor": rows[19]["event_sequence"] if len(rows)>20 else None}

    def _attempt(self, c, aid):
        r = c.execute(text("""SELECT a.*,v.title FROM app.review_attempts a
          JOIN app.question_versions v ON v.id=a.question_version_id WHERE a.id=:id"""), {"id": aid}).mappings().first()
        if not r:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "复习不存在或来源已失效")
        result = dict(r)
        # Old answer IDs are not exposed when their dependency has been withdrawn.
        result["reference_available"] = bool(r["answer_version_id"] and c.scalar(
            text("SELECT app.answer_visible(:id)"), {"id": r["answer_version_id"]}))
        if not result["reference_available"]:
            result["answer_version_id"] = None
        result["review"] = review_row(c, r["review_task_id"])
        result["next_review"] = None
        if r["status"] == "completed":
            nid = c.scalar(text("SELECT id FROM app.review_tasks WHERE parent_task_id=:id"), {"id": r["review_task_id"]})
            result["next_review"] = review_row(c, nid) if nid else None
            result["result"] = dict(c.execute(text("""SELECT recall_grade,used_hint,details,received_at FROM app.study_events
              WHERE id=:id"""), {"id": r["completed_event_id"]}).mappings().one())
        result["expired"] = c.scalar(text("SELECT expires_at<=now() FROM app.review_attempts WHERE id=:id"), {"id": aid})
        result["context_changed"] = result["review"]["row_version"] != r["task_row_version"] or result["review"]["needs_reconfirmation"]
        return result

    def attempt(self, token, aid):
        with self.db.authenticated(token) as (c, _):
            return self._attempt(c, aid)

    def reveal(self, token, aid, payload, key):
        with self.db.authenticated(token) as (c, _):
            r = command(c, "reveal", aid, payload, key)
            result = self._receipt(c, r)
            result["answer"] = answer_detail(c, result["attempt"]["answer_version_id"])
            return result

    def answers(self, token, qid):
        with self.db.authenticated(token) as (c, _):
            q = get_question(c, qid)
            rows = c.execute(text(ANSWER + """ WHERE v.question_id=:q AND
              app.learning_answer_valid(v.id,:q,:v) ORDER BY v.created_at DESC,v.id LIMIT 51"""),
              {"q": qid, "v": q["question_version_id"]}).mappings().all()
            return {"items": [dict(r) for r in rows[:50]], "has_more": len(rows)>50}

    def unavailable(self, token):
        with self.db.authenticated(token) as (c, _):
            return {"items": call(c, "SELECT app.learning_unavailable()")}

    def from_interview(self, token, sid, payload, key):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            batch_hash = digest([str(sid), payload.model_dump(mode="json")])
            prior = c.execute(text("""SELECT operation,payload_hash FROM app.learning_commands
              WHERE request_key=:k"""), {"k":key}).mappings().first()
            if prior and (prior["operation"] != "interview_reviews" or prior["payload_hash"] != batch_hash):
                raise ApiError(409,"IDEMPOTENCY_CONFLICT","请求标识已用于不同操作或内容")
            s = c.execute(text("SELECT id,status FROM app.interview_sessions WHERE id=:s FOR UPDATE"),
                          {"s": sid}).mappings().first()
            if not s or s["status"] != "completed":
                raise ApiError(409, "INTERVIEW_SOURCE_UNAVAILABLE", "请在面试结束后加入复习")
            results = {}
            for index, source in enumerate(payload.items):
                item = c.execute(text("""SELECT question_id,question_version_id FROM app.interview_items
                  WHERE id=:i AND session_id=:s AND app.interview_item_visible(id)"""),
                  {"i": source.item_id, "s": sid}).mappings().first()
                if not item:
                    raise ApiError(409, "INTERVIEW_SOURCE_UNAVAILABLE", "所选题目已不可用，请重新选择")
                value = ReviewCreate(question_id=item["question_id"], question_version_id=item["question_version_id"],
                                     date=payload.date, auto_continue=payload.auto_continue)
                # Entire batch payload and session participate in derived keys:
                # changed input with same original key must fail, not create another command.
                child_key = uuid5(NAMESPACE_URL, f"{key}:{index}")
                body = value.model_dump(mode="json")
                body["batch_hash"] = batch_hash
                receipt = command(c, "review_add", item["question_id"], body, child_key)
                task = receipt["review_task_id"]
                if not prior:
                    call(c, "SELECT app.learning_link(:t,:i,:a)",
                         {"t": task, "i": source.item_id, "a": source.assessment_id})
                    if receipt.get("primary_event_id"):
                        # Existing schedules and their active attempts are preserved.
                        call(c, "SELECT app.learning_mark_interview_origin(:t)", {"t":task})
                results[str(item["question_id"])] = review_row(c, task)
            if not prior:
                call(c,"SELECT app.learning_record_batch(:s,:t,:k,:h)",
                     {"s":sid,"t":next(iter(results.values()))["id"],"k":key,"h":batch_hash})
            return {"items": list(results.values())}
