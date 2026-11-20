"""Practice entry, private drafts and one user-authorized assessment per submission."""
from uuid import uuid4

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.memory.service import rpc
from backend.modules.mock_interviews.service import encode
from backend.modules.practice.criteria import VERSION, clean_proposals, criterion
from backend.modules.references.service import digest
from backend.modules.sources.service import lock_workspace

RETRYABLE = ("failed", "outcome_unknown", "invalidated")
MESSAGES = """SELECT id,role,body,intent FROM app.mock_interview_messages
              WHERE session_id=:s AND root_id=:root ORDER BY sequence_no"""


def missing():
    return ApiError(404, "PRACTICE_NOT_FOUND", "这条补练已不存在")


def changed():
    return ApiError(409, "PRACTICE_CHANGED", "练习已在其他页面更新，请同步后继续")


def unavailable():
    return ApiError(410, "PRACTICE_SOURCE_UNAVAILABLE", "原问答已不可用，你仍可查看或删除自己的练习回答")


def proposals(value, messages):
    # Re-resolve against current stored messages and derive the quote from the
    # range, rather than persisting a second copy of private interview content.
    bodies = {str(m["id"]): m["body"] for m in messages if m["role"] == "user"}
    restored = []
    for p in value or []:
        body = bodies.get(p["message_id"], "")
        if 0 <= p["start"] < p["end"] <= len(body):
            restored.append({k: p[k] for k in ("criterion", "question_id", "message_id")} |
                            {"quote": body[p["start"]:p["end"]]})
    return clean_proposals(restored, {"messages": messages})


class PracticeService:
    def __init__(self, db, signal=None):
        self.db, self.signal = db, signal

    @staticmethod
    def _messages(c, sid, root):
        return c.execute(text(MESSAGES), {"s": sid, "root": root}).mappings().all()

    def suggestions(self, c, session, reviews):
        if session["interaction_mode"] != "text":
            return []
        sid = session["id"]
        targets = {(str(t["review_id"]), t["criterion"]): t for t in c.execute(text("""
          SELECT t.id,t.review_id,t.criterion,t.disposition,
            EXISTS(SELECT 1 FROM app.practice_attempts a WHERE a.target_id=t.id AND a.job_id IS NOT NULL) AS practiced
          FROM app.practice_targets t WHERE t.session_id=:s AND t.rubric_version=:v
        """), {"s": sid, "v": VERSION}).mappings()}
        cards = []
        seen = set()
        for r in reviews:
            if not r["result"] or not r["result"].get("practice_candidates"):
                continue
            messages = self._messages(c, sid, r["root_id"])
            by_id = {str(m["id"]): m["body"] for m in messages}
            for p in proposals(r["result"]["practice_candidates"], messages):
                key = p["criterion"]
                t = targets.get((str(r["job_id"]), key))
                if (t and t["disposition"] in ("dismissed", "archived")) or key in seen:
                    continue
                cards.append({
                    "criterion": key, "root_id": r["root_id"], "review_id": r["job_id"],
                    "title": criterion(key)["title"], "goal": criterion(key)["goal"],
                    "observation": criterion(key)["observation"],
                    "question": by_id[p["question_id"]], "quote": by_id[p["message_id"]][p["start"]:p["end"]],
                    "saved": bool(t and t["disposition"] == "saved"), "practiced": bool(t and t["practiced"]),
                })
                seen.add(key)
                if len(cards) == 3:
                    return cards
        return cards

    def _target(self, c, target_id, lock=False):
        row = c.execute(text("SELECT * FROM app.practice_targets WHERE id=:id" + (" FOR UPDATE" if lock else "")),
                        {"id": target_id}).mappings().first()
        if row is None:
            raise missing()
        return row

    def choose(self, token, sid, choice):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            review = c.execute(text("""
              SELECT r.result FROM app.mock_interview_reviews r JOIN app.mock_interview_sessions s ON s.id=r.session_id
              WHERE r.session_id=:s AND r.root_id=:root AND r.job_id=:review AND r.result IS NOT NULL
                AND s.status='ended' AND s.interaction_mode='text' AND s.deleted_at IS NULL
                AND app.mock_sources_valid(s.id) AND NOT app.practice_has_voice(s.id)
            """), {"s": sid, "root": choice.root_id, "review": choice.review_id}).scalar_one_or_none()
            if review is None:
                raise unavailable()
            p = None
            if choice.criterion != "original":
                p = next((x for x in proposals(review.get("practice_candidates"), self._messages(c, sid, choice.root_id))
                          if x["criterion"] == choice.criterion), None)
                if not p:
                    raise changed()
            args = {"w": who["workspace_id"], "u": who["user_id"], "s": sid, "root": choice.root_id,
                    "review": choice.review_id, "criterion": choice.criterion, "v": VERSION,
                    "q": p["question_id"] if p else choice.root_id, "a": p["message_id"] if p else None,
                    "start": p["start"] if p else None, "end": p["end"] if p else None,
                    "disposition": {"save": "saved", "dismiss": "dismissed", "open": "active"}[choice.action]}
            target_id = c.scalar(text("""
              INSERT INTO app.practice_targets(workspace_id,owner_user_id,session_id,root_id,review_id,criterion,rubric_version,
                question_id,anchor_id,start_cp,end_cp,disposition)
              VALUES(:w,:u,:s,:root,:review,:criterion,:v,:q,:a,:start,:end,:disposition)
              ON CONFLICT(owner_user_id,review_id,criterion,rubric_version) DO UPDATE SET
                disposition=CASE WHEN :disposition='active' AND practice_targets.disposition IN ('active','saved')
                  THEN practice_targets.disposition ELSE :disposition END, updated_at=now()
              RETURNING id
            """), args)
            if choice.action == "open":
                c.execute(text("""
                   INSERT INTO app.practice_attempts(workspace_id,owner_user_id,target_id,request_key)
                   SELECT :w,:u,:id,:key WHERE NOT EXISTS(SELECT 1 FROM app.practice_attempts WHERE target_id=:id)
                """), {"w": who["workspace_id"], "u": who["user_id"], "id": target_id, "key": uuid4()})
            return {"id": target_id}

    @staticmethod
    def _attempt(c, target_id, attempt_id, lock=False):
        row = c.execute(text("SELECT * FROM app.practice_attempts WHERE id=:id AND target_id=:target" +
                             (" FOR UPDATE" if lock else "")), {"id": attempt_id, "target": target_id}).mappings().first()
        if row is None:
            raise missing()
        return row

    @staticmethod
    def _check_available(c, target):
        if not rpc(c, "SELECT app.practice_refresh(:id)", {"id": target["id"]}):
            raise unavailable()

    def list(self, token, before=None):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text("""
              SELECT t.id,t.session_id,t.criterion,t.updated_at,t.disposition,
                (s.deleted_at IS NULL AND s.status='ended' AND s.interaction_mode='text'
                  AND app.mock_sources_valid(s.id) AND r.result IS NOT NULL) AS available,
                a.id AS attempt_id,a.job_status,a.attempt_status
              FROM (SELECT * FROM app.practice_targets WHERE (CAST(:before AS uuid) IS NULL OR
                (updated_at,id)<(SELECT updated_at,id FROM app.practice_targets WHERE id=CAST(:before AS uuid)))
                AND (disposition='saved' OR EXISTS(SELECT 1 FROM app.practice_attempts a WHERE a.target_id=practice_targets.id))
                ORDER BY updated_at DESC,id DESC LIMIT 31) t
              JOIN app.mock_interview_sessions s ON s.id=t.session_id
              LEFT JOIN app.mock_interview_reviews r ON r.session_id=t.session_id AND r.root_id=t.root_id AND r.job_id=t.review_id
              LEFT JOIN LATERAL (
                SELECT a.id,j.status AS job_status, CASE WHEN a.job_id IS NULL THEN 'draft' ELSE 'submitted' END AS attempt_status
                FROM app.practice_attempts a LEFT JOIN app.coaching_jobs j ON j.id=a.job_id
                WHERE a.target_id=t.id ORDER BY a.created_at DESC,a.id DESC LIMIT 1
              ) a ON true
              ORDER BY t.updated_at DESC,t.id DESC
            """), {"before": before}).mappings().all()
            return {"items": [dict(r) | {"title": criterion(r["criterion"])["title"]} for r in rows[:30]],
                    "next_cursor": rows[29]["id"] if len(rows) > 30 else None}

    def detail(self, token, target_id, selected=None):
        with self.db.authenticated(token) as (c, _):
            t = self._target(c, target_id)
            available = rpc(c, "SELECT app.practice_refresh(:id)", {"id": target_id})
            available = bool(available)
            rows = c.execute(text("""
              SELECT a.id,a.created_at,a.job_id,a.row_version,a.assistance,j.status,j.error_code,j.attempt
              FROM app.practice_attempts a LEFT JOIN app.coaching_jobs j ON j.id=a.job_id
              WHERE a.target_id=:t ORDER BY a.created_at DESC,a.id DESC LIMIT 30
            """), {"t": target_id}).mappings().all()
            if not selected:
                selected = rows[0]["id"] if rows else None
            attempt = c.execute(text("""
              SELECT a.id,a.body,a.assistance,a.row_version,a.job_id,j.status,j.error_code,j.attempt,
                CASE WHEN j.status='succeeded' AND :available THEN j.result END AS result
              FROM app.practice_attempts a LEFT JOIN app.coaching_jobs j ON j.id=a.job_id
              WHERE a.target_id=:t AND a.id=:id
            """), {"t": target_id, "id": selected, "available": available}).mappings().first()
            meta = criterion(t["criterion"])
            messages = self._messages(c, t["session_id"], t["root_id"]) if available else []
            by_id = {str(m["id"]): m["body"] for m in messages}
            result = dict(attempt) if attempt else None
            old = None
            if messages and t["anchor_id"]:
                old = by_id.get(str(t["anchor_id"]), "")[t["start_cp"]:t["end_cp"]]
            if result and result["result"]:
                result["result"] = present(result["result"], by_id, result["body"], result["assistance"])
            cursor = c.scalar(text("SELECT COALESCE(max(sequence_no),0) FROM app.mock_interview_events WHERE session_id=:s"),
                              {"s": t["session_id"]}) if available else 0
            return {"id": target_id, "session_id": t["session_id"], "criterion": t["criterion"],
                    "disposition": t["disposition"], "available": available, "title": meta["title"], "goal": meta["goal"],
                    "question": by_id.get(str(t["question_id"])), "old_quote": old,
                    "event_cursor": cursor, "messages": [dict(m) for m in messages], "attempt": result,
                    "attempts": [dict(r) for r in rows]}

    def start(self, token, target_id, key):
        with self.db.authenticated(token) as (c, who):
            t = self._target(c, target_id, lock=True)
            self._check_available(c, t)
            a = c.execute(text("""
              SELECT a.id,a.job_id,j.status,a.request_key FROM app.practice_attempts a
              LEFT JOIN app.coaching_jobs j ON j.id=a.job_id WHERE a.target_id=:t
                AND (a.request_key=:key OR a.job_id IS NULL OR j.status IN ('queued','running','saved'))
              ORDER BY (a.request_key=:key) DESC NULLS LAST,a.created_at DESC,a.id DESC LIMIT 1
            """), {"t": target_id, "key": key}).mappings().first()
            if a:
                return {"id": a["id"]}
            aid = c.scalar(text("""
              INSERT INTO app.practice_attempts(workspace_id,owner_user_id,target_id,request_key,assistance)
              VALUES(:w,:u,:t,:k,:help) RETURNING id
            """), {"w": who["workspace_id"], "u": who["user_id"], "t": target_id, "k": key, "help": 3 if t["reference_seen"] else 0})
            c.execute(text("UPDATE app.practice_targets SET updated_at=now() WHERE id=:id"), {"id": target_id})
            return {"id": aid}

    def draft(self, token, target_id, attempt_id, data):
        with self.db.authenticated(token) as (c, _):
            self._target(c, target_id)
            a = self._attempt(c, target_id, attempt_id, lock=True)
            if a["row_version"] != data.row_version or a["job_id"]:
                raise changed()
            row = c.execute(text("""
              UPDATE app.practice_attempts SET body=:body,assistance=greatest(assistance,:help),
                row_version=row_version+1,updated_at=now() WHERE id=:id RETURNING row_version,assistance
            """), {"id": attempt_id, "body": data.body, "help": data.assistance}).mappings().one()
            return dict(row)

    def hint(self, token, target_id, attempt_id, level):
        with self.db.authenticated(token) as (c, _):
            t = self._target(c, target_id)
            self._check_available(c, t)
            a = self._attempt(c, target_id, attempt_id, lock=True)
            if a["job_id"]:
                raise changed()
            c.execute(text("UPDATE app.practice_attempts SET assistance=greatest(assistance,:level) WHERE id=:id"),
                      {"level": level, "id": attempt_id})
            return {"text": criterion(t["criterion"])["hints"][level-1], "assistance": max(level, a["assistance"])}

    def submit(self, token, target_id, attempt_id, data, key):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            t = self._target(c, target_id, lock=True)
            a = self._attempt(c, target_id, attempt_id, lock=True)
            self._check_available(c, t)
            body = data.body.strip()
            hashed = digest([str(attempt_id), data.model_dump(mode="json")])
            prior = c.execute(text("SELECT id,kind,payload_hash FROM app.coaching_jobs WHERE request_key=:k"),
                              {"k": key}).mappings().first()
            if prior:
                if prior["kind"] != "practice_assess" or prior["payload_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "这次提交标记已用于其他回答")
                return {"id": prior["id"]}
            if data.row_version != a["row_version"]:
                raise changed()
            if not body:
                raise ApiError(422, "ANSWER_REQUIRED", "写下你的回答后再提交")
            old = c.execute(text("SELECT status,attempt FROM app.coaching_jobs WHERE id=:j"),
                            {"j": a["job_id"]}).mappings().first() if a["job_id"] else None
            if old and (not data.retry or old["status"] not in RETRYABLE or old["attempt"] >= 3 or a["body"] != body):
                raise changed()
            if not old and data.retry:
                raise changed()
            if c.scalar(text("""SELECT EXISTS(SELECT 1 FROM app.practice_attempts a
                    JOIN app.coaching_jobs j ON j.id=a.job_id WHERE a.target_id=:t AND a.id<>:a
                    AND j.status IN ('queued','running','saved'))"""), {"t": target_id, "a": attempt_id}):
                raise ApiError(409, "PRACTICE_BUSY", "这道题已有一次作答在分析，完成后可以再次评估")
            if c.scalar(text("""SELECT count(*) FROM app.coaching_jobs WHERE kind='practice_assess'
                              AND owner_user_id=:u AND (status IN ('queued','saved') OR
                              status='running' AND (started_at IS NULL OR lease_until>=clock_timestamp()))"""), {"u": who["user_id"]}) >= 3:
                raise ApiError(429, "PRACTICE_BUSY", "已有 3 份回答在分析，等其中一份完成后再提交")
            model = c.scalar(text("""SELECT id FROM app.model_configs WHERE purpose='chat'
              AND enabled AND deleted_at IS NULL ORDER BY is_default DESC,created_at,id LIMIT 1"""))
            if model is None:
                raise ApiError(422, "MODEL_MISSING", "草稿可以继续保存。要获得 AI 对照，请先在模型设置添加聊天模型。")
            epoch = c.scalar(text("SELECT epoch FROM app.mock_interview_sessions WHERE id=:id"), {"id": t["session_id"]})
            payload = {"epoch": epoch, "attempt_id": attempt_id, "rubric_version": t["rubric_version"],
                       "criterion": criterion(t["criterion"])["rule"]}
            job = rpc(c, """SELECT app.coaching_enqueue('practice_assess',:session,CAST(:p AS jsonb),
                              NULL,:model,:key,:hash,0)""",
                      {"session": t["session_id"], "p": encode(payload), "model": model, "key": key, "hash": hashed})
            if old:
                rpc(c, "SELECT app.coaching_retry_link(:a,:b)", {"a": a["job_id"], "b": job})
            c.execute(text("""UPDATE app.practice_attempts SET job_id=:j,body=:body,
              assistance=greatest(assistance,:help),row_version=row_version+1,updated_at=now() WHERE id=:a"""),
                      {"j": job, "a": attempt_id, "body": body, "help": 3 if t["reference_seen"] and not old else data.assistance})
            c.execute(text("UPDATE app.practice_targets SET updated_at=now() WHERE id=:id"), {"id": target_id})
        if self.signal:
            self.signal.wake()
        return {"id": job}

    def reference(self, token, target_id, attempt_id):
        with self.db.authenticated(token) as (c, _):
            t = self._target(c, target_id, lock=True)
            self._check_available(c, t)
            result = c.execute(text("""
              SELECT j.result->>'sample' FROM app.practice_attempts a JOIN app.coaching_jobs j ON j.id=a.job_id
              WHERE a.id=:a AND a.target_id=:t AND j.kind='practice_assess' AND j.status='succeeded'
            """), {"a": attempt_id, "t": target_id}).scalar_one_or_none()
            if not result:
                raise missing()
            c.execute(text("UPDATE app.practice_targets SET reference_seen=true WHERE id=:t"), {"t": target_id})
            c.execute(text("UPDATE app.practice_attempts SET assistance=3 WHERE target_id=:t AND job_id IS NULL"),
                      {"t": target_id})
            return {"sample": result}

    def disposition(self, token, target_id, saved):
        with self.db.authenticated(token) as (c, _):
            t = self._target(c, target_id, lock=True)
            if saved:
                self._check_available(c, t)
            c.execute(text("UPDATE app.practice_targets SET disposition=:d,updated_at=now() WHERE id=:id"),
                      {"id": target_id, "d": "saved" if saved else "archived"})

    def forget(self, token, target_id, attempt_id):
        with self.db.authenticated(token) as (c, _):
            self._attempt(c, target_id, attempt_id)
            if not rpc(c, "SELECT app.practice_forget_attempt(:id)", {"id": attempt_id}):
                raise missing()


def present(result, messages, body, assistance):
    result = {k: v for k, v in result.items() if k != "sample"}
    for name in ("before", "after"):
        item = result[name]
        if not item or not item["evidence"]:
            continue
        e = item["evidence"]
        source = body if name == "after" else messages.get(e["message_id"], "")
        result[name] = {**item, "quote": source[e["start"]:e["end"]]}
    before, after = result["before"], result["after"]
    grades = {"missing": 0, "partial": 1, "shown": 2}
    if before is None:
        comparison = "standalone"
    elif before["grade"] not in grades or after["grade"] not in grades:
        comparison = "incomparable"
    elif assistance:
        comparison = "assisted"
    elif grades[after["grade"]] > grades[before["grade"]]:
        comparison = "improved"
    elif grades[after["grade"]] < grades[before["grade"]]:
        comparison = "less_evident"
    else:
        comparison = "same"
    return {**result, "comparison": comparison}
