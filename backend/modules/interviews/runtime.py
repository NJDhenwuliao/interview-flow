"""Fenced interview graph runtime. No model retries except explicit durable consent."""
import json
import re
from backend.core.paths import BACKEND_ROOT

from langgraph.types import Command
from langsmith import tracing_context
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.core.errors import ApiError
from backend.modules.interviews.graph import build_graph
from backend.modules.interviews.schemas import InterviewPlan, EvaluationResult, ReportResult, validate_evaluation
from backend.modules.interviews.schemas import TrainingEvaluationResult, validate_training_evaluation
from backend.infrastructure.models.chat_gateway import MAX_OUTPUT_TOKENS
from backend.modules.references.chunking import tokens
from backend.infrastructure.database.checkpoints import ScopedCheckpointSaver
from backend.modules.references.service import digest
from backend.modules.retrieval.service import rank_candidates

ASSETS = BACKEND_ROOT


class ExecutionBlocked(Exception):
    def __init__(self, code, stage):
        self.code, self.stage = code, stage


class InterviewRuntime:
    def __init__(self, engine, job, gateway, embedding_gateway=None):
        self.engine, self.job, self.gateway, self.embedding_gateway = engine, job, gateway, embedding_gateway

    def rpc(self, function, **values):
        # SQL identifiers come only from this module's fixed call sites.
        names = {"interview_worker_read", "interview_worker_step", "interview_invocation",
                 "interview_retrieve", "interview_heartbeat"}
        if function not in names:
            raise ValueError("Unknown interview tool")
        params = {"r": self.job["run_id"], "l": self.job["lease"]}
        arguments = [":r", ":l"]
        for key, value in values.items():
            params[key] = json.dumps(value, ensure_ascii=False, default=str) if key == "data" else value
            arguments.append(f"CAST(:{key} AS jsonb)" if key == "data" else f":{key}")
        try:
            with self.engine.begin() as c:
                c.execute(text("SET LOCAL statement_timeout='10s'"))
                if not (function == "interview_invocation" and values.get("op") == "finish"):
                    # Hashes and fixed names only; never duplicate prompts/answers/keys.
                    c.scalar(text("SELECT app.interview_audit_tool(:r,:l,:tool,:action,:hash)"), {
                        "r": self.job["run_id"], "l": self.job["lease"], "tool": function,
                        "action": values.get("op"), "hash": digest(values)})
                return c.scalar(text(f"SELECT app.{function}({','.join(arguments)})"), params)
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) != "42501":
                raise
            stage = "report" if self.job["stage"] == "report" else (
                "plan" if values.get("data", {}).get("kind") == "plan" else "evaluation")
            raise ExecutionBlocked("INPUT_VERSION_CHANGED", stage) from None

    def read(self):
        return self.rpc("interview_worker_read")

    def step(self, op, **data):
        return self.rpc("interview_worker_step", op=op, data=data)

    def _model(self, kind, step_key, content, schema, limit, validate):
        snapshot = self.read()  # Recheck before every external call, including replays.
        config, s = snapshot["config"], snapshot["session"]
        if not config:
            raise ExecutionBlocked("MODEL_CONFIG_CHANGED", kind)
        model_snapshot = {k: config[k] for k in ("id", "name", "provider", "model", "base_url")}
        model_snapshot["row_version"] = s["config_version"]
        prefix = "training" if s.get("policy_version") == "training_policy_v1" else "interview"
        version = "v3" if prefix == "training" and kind == "evaluation" else ("v2" if prefix == "training" and kind == "report" else "v1")
        prompt = (ASSETS/"prompts"/f"{prefix}_{kind}_{version}.txt").read_text(encoding="utf-8")
        messages = [
            {"role": "system", "content": prompt+"\nJSON Schema:\n"+json.dumps(schema.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps(content, ensure_ascii=False, default=str)},
        ]
        if sum(len(m["content"]) for m in messages)>65000:
            raise ExecutionBlocked("INTERVIEW_INPUT_LIMIT", kind)
        attempt = self.rpc("interview_invocation", op="begin", data={
            "kind": kind, "step_key": step_key, "input_hash": digest([content, model_snapshot, prompt]),
            "model_snapshot": model_snapshot})
        if not attempt.get("fresh"):
            if attempt["status"] == "succeeded":
                return attempt
            code = "SESSION_BUDGET_EXHAUSTED" if attempt["status"] == "budget_exhausted" else (
                attempt.get("error_code") or "MODEL_OUTCOME_UNKNOWN")
            raise ExecutionBlocked(code, kind)
        usage = {}
        try:
            options = {"max_output_tokens": limit}
            if limit > 6000:
                options["timeout_seconds"] = 150
            raw, usage = self.gateway.call(config, messages, **options)
            # Unwrap only an entire JSON block; never extract arbitrary fragments.
            fenced = re.fullmatch(r"\s*```(?:json)?\s*\n(.*?)\n```\s*", raw, re.S | re.I)
            if fenced:
                raw = fenced.group(1)
            result = validate(schema.model_validate_json(raw)).model_dump(mode="json")
        except ApiError as exc:
            code, usage = exc.code, getattr(exc, "usage", usage)
            result = None
        except (ValueError, TypeError, KeyError):
            code, result = "INTERVIEW_MODEL_INVALID", None
        except Exception:
            code, result = "MODEL_OUTCOME_UNKNOWN", None
        else:
            code = None
        # This transaction precedes all domain publishing. If it fails, leave the
        # attempt started so reconciliation blocks rather than silently recharging.
        saved = self.rpc("interview_invocation", op="finish", data={
            "id": attempt["id"], "status": "succeeded" if result is not None else (
                "outcome_unknown" if code == "MODEL_OUTCOME_UNKNOWN" else "failed"),
            "result": result, "usage": usage, "error": code})
        if not saved:
            raise ExecutionBlocked("EXECUTION_EXPIRED", kind)
        if code:
            raise ExecutionBlocked(code, kind)
        return saved

    def plan(self, snap):
        s = snap["session"]
        available = [q for q in snap["candidates"] if q["valid"]]
        if len(available) < s["question_limit"]:
            raise ExecutionBlocked("INPUT_VERSION_CHANGED", "plan")
        required = set(s["settings"]["target"]["topics"])
        available.sort(key=lambda q: (-len(set(q["topics"]) & required), q["id"]))
        # Training uses a reproducible question queue. Do not pay a model to
        # invent a simulated interview plan from questions already selected.
        depth = "tradeoffs" if (s["settings"]["target"].get("required_experience_months") or 0)>=36 else "principles"
        plan = {"items": [{"candidate_id": q["id"], "depth": depth,
                          "reason": "按训练范围与知识点匹配排序，题目来自已保存的题库"}
                         for q in available[:s["question_limit"]]]}
        self.step("plan", **plan, hash=digest(plan), origin="training_rules")

    def evidence(self, snap):
        s, item = snap["session"], snap["current_item"]
        query_text = item["prompt_text"]
        keywords = tokens(query_text)[:120]
        query = " | ".join("'" + t.replace("'", "''") + "'" for t in keywords) or "'__empty__'"
        found = self.rpc("interview_retrieve", item=item["id"], query=query, vector=None)
        if "bundle" in found:
            return found["bundle"], found["evidence"]
        strategy, fallback = s["settings"]["strategy"], None
        if strategy == "hybrid" and s["settings"]["reference_ids"]:
            try:
                config = snap["embedding_config"]
                if not config or not self.embedding_gateway:
                    raise ExecutionBlocked("EMBEDDING_CONFIG_UNAVAILABLE", "evaluation")
                if not snap["indexes_ready"]:
                    raise ExecutionBlocked("INDEX_NOT_READY", "evaluation")
                hash_value = digest([query_text, config["id"], s["embedding_config_version"]])
                call = self.rpc("interview_invocation", op="begin", data={
                    "kind": "embedding", "step_key": "embedding:"+item["id"], "input_hash": hash_value,
                    "model_snapshot": {k: config[k] for k in ("id", "model", "base_url", "dimensions")}})
                if call.get("fresh"):
                    try:
                        vectors, usage = self.embedding_gateway.embed(config, [query_text])
                    except ApiError as exc:
                        self.rpc("interview_invocation", op="finish", data={"id": call["id"],
                            "status": "outcome_unknown" if exc.code == "EMBEDDING_OUTCOME_UNKNOWN" else "failed",
                            "result": None, "usage": getattr(exc, "usage", {}), "error": exc.code})
                        raise ExecutionBlocked(exc.code, "evaluation") from None
                    call = self.rpc("interview_invocation", op="finish", data={"id": call["id"],
                        "status": "succeeded", "result": {"vector": vectors[0]}, "usage": usage})
                if not call or call["status"] != "succeeded":
                    raise ExecutionBlocked("SESSION_BUDGET_EXHAUSTED" if call and call["status"] == "budget_exhausted"
                                           else "EMBEDDING_OUTCOME_UNKNOWN", "evaluation")
                found = self.rpc("interview_retrieve", item=item["id"], query=query,
                                 vector=json.dumps(call["result"]["vector"]))
            except ExecutionBlocked as exc:
                if not s["settings"]["allow_keyword_fallback"]:
                    raise
                strategy, fallback = "keyword", exc.code
        evidence = rank_candidates(found, strategy)
        self.step("bundle", hash=digest([item["id"], query_text]), strategy=strategy, fallback=fallback, evidence=evidence)
        fixed = self.rpc("interview_retrieve", item=item["id"], query=query, vector=None)
        return fixed["bundle"], fixed["evidence"]

    def evaluation(self, snap):
        item, answer, s = snap["current_item"], snap["answer"], snap["session"]
        if not answer:
            raise ExecutionBlocked("ANSWER_NOT_AVAILABLE", "evaluation")
        bundle, evidence = self.evidence(snap)
        candidate = next(q for q in snap["candidates"] if q["question_id"] == item["question_id"])
        training = s.get("policy_version") == "training_policy_v1"
        rubric = json.loads((ASSETS/"rubrics"/("training_v2.json" if training else "interview_v1.json")).read_text(encoding="utf-8"))
        call = self._model("evaluation", "evaluation:"+item["id"], {
            "target": s["settings"]["target"], "prompt": item["prompt_text"], "kind": candidate["kind"],
            "learner_context": s.get("learner_context") or {},
            "depth": item["depth"], "answer": answer["body"], "evidence": evidence, "rubric": rubric,
            "history": [{"prompt": h["prompt"], "body": h["body"][:1500]} for h in snap["history"][:-1]][-2:],
        }, TrainingEvaluationResult if training else EvaluationResult, MAX_OUTPUT_TOKENS if training else 6000,
            lambda r: (validate_training_evaluation if training else validate_evaluation)(
                r, answer["body"], {e["label"] for e in evidence}, candidate["kind"]))
        self.step("evaluation", invocation_id=call["id"])

    def report(self, snap):
        s = snap["session"]
        assessments = [a for a in snap["assessments"] if a["created_at"] <= s["finished_at"]]
        facts = snap["facts"]
        summary = {**facts, "target": s["settings"]["target"], "mode": s["mode"],
                   "limitations": "AI练习评价尚未人工校准；无资料时可按模型知识评分，未独立核验；费用以供应商账单为准。"}
        call = None
        if assessments:
            allowed = {a["id"] for a in assessments}
            def validate(result):
                if any(str(a) not in allowed for x in result.suggestions for a in x.assessment_ids):
                    raise ValueError("Report citation outside frozen assessments")
                return result
            call = self._model("report", "report:v1", {
                "facts": summary, "learner_context": s.get('learner_context') or {}, "assessments": [
                    {k: (a[k][:500] if k == "rationale" else a.get(k))
                     for k in ("id", "dimension", "state", "score", "score_scale", "basis", "rationale", "uncertainty")} for a in assessments],
            }, ReportResult, 2500, validate)
        self.step("report", summary=summary, hash=digest([summary, [a["id"] for a in assessments]]),
                  invocation_id=call["id"] if call else None)

    def advance(self, snap):
        s = snap["session"]
        if snap.get("command") and s["status"] == "processing":
            self.step("consume", id=snap["command"]["id"])
        if self.job["stage"] == "report":
            if s["report_status"] not in ("ready", "partial"):
                self.report(snap)
            return True
        if s["status"] == "completed":
            return True
        if s["status"] == "preparing":
            self.plan(snap)
            return False
        if s["status"] in ("waiting_user", "awaiting_confirmation"):
            return False
        item = snap["current_item"]
        if not item:
            selected = next(p for p in snap["plan"] if p["state"] == "selected")
            candidate = next(q for q in snap["candidates"] if q["id"] == selected["candidate_id"])
            self.step("ask", step_key="main:"+str(selected["ordinal"]), hash=digest(candidate["title"]))
            return False
        if item["status"] == "answered":
            evaluation = next((e for e in snap["evaluations"] if e["item_id"] == item["id"]), None)
            if not evaluation and s["error_code"] != "EVALUATION_SKIPPED":
                self.evaluation(snap)
                # Publish and checkpoint before another activation advances the topic.
                return False
            timed_out = snap["elapsed_seconds"] >= s["settings"]["minutes"]*60
            if evaluation and evaluation["action"] == "finish" and s.get("policy_version") != "training_policy_v1":
                self.step("covered", skipped=False)
                self.step("close", reason="model_finish")
                return True
            if evaluation and evaluation["action"] == "follow_up" and not timed_out:
                followed = self.step("follow", step_key="follow:"+item["id"], text=evaluation["follow_up"],
                                     hash=digest(evaluation["follow_up"]))
                if followed:
                    return False
        self.step("covered", skipped=item["status"] == "skipped")
        snap = self.read()
        left = [p for p in snap["plan"] if p["state"] == "selected"]
        elapsed = snap["elapsed_seconds"]
        if not left or elapsed >= s["settings"]["minutes"]*60:
            self.step("close", reason="time_limit" if elapsed >= s["settings"]["minutes"]*60 else "question_limit")
            return True
        candidate = next(q for q in snap["candidates"] if q["id"] == left[0]["candidate_id"])
        next_item = self.step("ask", step_key="main:"+str(left[0]["ordinal"]), hash=digest(candidate["title"]))
        if not next_item:
            self.step("close")
            return True
        return False


def process_one(engine, gateway, embedding_gateway=None):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        c.execute(text("SELECT app.interview_cleanup()"))
        job = c.scalar(text("SELECT app.claim_interview()"))
    if not job:
        return False
    if job.get("skipped"):
        return True
    runtime = InterviewRuntime(engine, job, gateway, embedding_gateway)
    saver = ScopedCheckpointSaver(engine, job["run_id"], job["lease"], job["thread_id"])
    graph = build_graph(runtime, saver)
    config = {"configurable": {"thread_id": job["thread_id"]}, "recursion_limit": 8,
              "callbacks": [], "metadata": {"workflow": "interview_v1"}}
    try:
        # Even when the host has LANGSMITH_TRACING set, private interviews do not
        # enable third-party tracing through this workflow.
        with tracing_context(enabled=False):
            return _activate(runtime, graph, config, job)
    except ExecutionBlocked as exc:
        try:
            runtime.step("block", error=exc.code, stage=exc.stage)
        except Exception:
            pass
    return True


def _activate(runtime, graph, config, job):
    state = graph.get_state(config)
    if not state.values:
        incoming = {"session_id": job["session_id"], "activation": 0, "terminal": False}
    elif any(t.interrupts for t in state.tasks):
        incoming = Command(resume=True)
    elif state.next:
        incoming = None
    else:
        incoming = {"session_id": job["session_id"], "activation": state.values["activation"], "terminal": False}
    graph.invoke(incoming, config, durability="sync")
    result = graph.get_state(config)
    if result.values.get("terminal"):
        runtime.step("done")
    else:
        snapshot = runtime.read()
        waiting = snapshot["session"]["status"] in ("waiting_user", "awaiting_confirmation")
        if waiting and not any(t.interrupts for t in result.tasks) and result.next:
            graph.invoke(None, config, durability="sync")
        runtime.step("park" if waiting else "yield")
    return True
