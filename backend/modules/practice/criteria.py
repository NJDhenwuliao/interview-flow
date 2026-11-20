"""Versioned, narrowly scoped practice criteria. No generative question on open."""
import re
from typing import Literal
from uuid import UUID

from pydantic import Field, ValidationError

from backend.core.schemas import InputModel

VERSION = 1
MAX_BASELINE = 12000

CRITERIA = {
    "recovery": {
        "title": "讲清失败后的恢复与兜底",
        "observation": "这次回答可以补上失败后如何恢复，以及一直失败怎么兜底。",
        "goal": "说清一次失败怎么发现、怎样恢复，以及反复失败怎么控制影响。",
        "rule": "完整：给出可执行的故障识别、恢复机制和持续失败边界。认可重试、补偿、降级、限时失效等适合题意的替代路径，不强制使用某组件。",
        "hints": ["沿着正常路径走到失败点：系统怎么知道没有成功？", "想想恢复的触发条件、安全重试或补偿，以及一直失败时的上限或兜底。"],
        "applicable": re.compile(r"(?:失败|异常|超时|故障|宕机|不可用).{0,32}(?:怎么|怎样|如何|怎么办|处理|恢复|兜底|应对|设计)|(?:怎么|怎样|如何).{0,32}(?:失败|异常|超时|故障|宕机|不可用)"),
    },
    "tradeoff": {
        "title": "讲清方案取舍",
        "observation": "这次回答可以补上为什么选这个方案，以及什么条件下会换方案。",
        "goal": "说清你为什么会选这个方案、会付出什么代价、何时会换方案。",
        "rule": "完整：两个可行方向或选择边界、与题目约束相关的代价、清楚的选择依据。可从资源、复杂度、一致性、延迟等适用维度作答。",
        "hints": ["这里有哪些能影响选择的实际约束？", "试着用「条件 A 时我选…；如果转为 B，我会…，代价是…」表达。"],
        "applicable": re.compile(r"取舍|权衡|优缺点|为什么不用|为什么选|如何选型|怎么选型|哪种方案|区别.*场景"),
    },
    "measurement": {
        "title": "说清如何验证性能改进",
        "observation": "这次回答可以补上用什么指标、怎样对照验证改进。",
        "goal": "说清测什么、怎么在相近条件下对比，以及怎么识别改进的副作用。",
        "rule": "完整：有与问题相符的指标、可信的对照方法和边界或副作用。允许合成压测或线上灰度等不同方法；不能把未测量的数字冒充事实。",
        "hints": ["如果要说服同事这个改动有效，你第一步会看什么？", "把同样的负载、数据规模、预热状态，和延迟分位数、错误率等适用指标联系起来。"],
        "applicable": re.compile(r"(?:性能|优化|延迟|吞吐).{0,30}(?:验证|评估|测量|压测|衡量|如何证明)|(?:验证|评估|测量|压测|衡量|如何证明).{0,30}(?:性能|优化|延迟|吞吐)"),
    },
}
GENERAL = {
    "title": "用原题再答一次",
    "goal": "直接回应原问题，解释关键机制，把重要条件或边界说清楚。",
    "rule": "根据原题独立给出针对这次回答的反馈。可接受不同有效方案；不评价原回答，不假定曾经有任何不足。",
    "hints": ["先用一句话直接回应问题，再解释为什么。", "加一个能验证说明的具体例子，交代方案失效的条件。"],
}
CriterionId = Literal["recovery", "tradeoff", "measurement"]


class Proposal(InputModel):
    criterion: CriterionId
    question_id: UUID
    message_id: UUID
    quote: str = Field(min_length=4, max_length=180)


def criterion(key: str) -> dict:
    return CRITERIA.get(key, GENERAL)


def clean_proposals(value, payload):
    """Reject ungrounded annotations independently of the report's score."""
    messages = payload.get("messages", [])
    if (not isinstance(value, list) or not messages or payload.get("target", {}).get("interaction_mode") == "voice"
            or sum(len(m["body"]) for m in messages) > MAX_BASELINE):
        return []
    by_id = {str(m["id"]): (i, m) for i, m in enumerate(messages)}
    result = []
    for item in value[:2]:
        try:
            p = Proposal.model_validate(item)
        except ValidationError:
            continue
        pair = by_id.get(str(p.message_id))
        asked = by_id.get(str(p.question_id))
        if not pair or not asked:
            continue
        qi, question = asked
        ai, answer = pair
        # Start conservatively: require a direct pair with no later substantive
        # answer in this topic. The model sees earlier turns, not just the quote.
        if (qi + 1 != ai or question["role"] != "assistant" or answer["role"] != "user"
                or answer.get("intent") != "answer" or not answer["body"].strip()
                or re.fullmatch(r"(?:(?:我)?(?:不知道|不太会|没想过|不会|不了解)|跳过)[。！!. ]*", answer["body"].strip())
                or any(m["role"] == "user" for m in messages[ai+1:])
                or not CRITERIA[p.criterion]["applicable"].search(question["body"])):
            continue
        if any(other["criterion"] == p.criterion for other in result):
            continue
        start = answer["body"].find(p.quote)
        if start < 0 or answer["body"].find(p.quote, start + 1) != -1:
            continue
        result.append({**p.model_dump(mode="json", exclude={"quote"}), "start": start, "end": start + len(p.quote)})
    return result


class Assessment(InputModel):
    grade: Literal["shown", "partial", "missing", "unclear"]
    quote: str = Field(default="", max_length=280)
    message_id: UUID | None = None


class PracticeOutput(InputModel):
    before: Assessment | None = None
    after: Assessment
    feedback: str = Field(min_length=1, max_length=420)
    next_step: str = Field(min_length=1, max_length=360)
    sample: str = Field(min_length=1, max_length=1800)


def assess_result(raw, inputs):
    value = PracticeOutput.model_validate(raw)
    comparable = bool(inputs["baseline"])
    if comparable != (value.before is not None):
        raise ValueError("Invalid practice assessment scope")
    result = value.model_dump(mode="json", exclude={"before", "after"})
    for field in ("feedback", "next_step", "sample"):
        result[field] = result[field].strip()
        if not result[field]:
            raise ValueError("Empty practice feedback")
    for name, check in (("before", value.before), ("after", value.after)):
        if check is None:
            result[name] = None
            continue
        bodies = {str(m["id"]): m["body"] for m in inputs["baseline"] if m["role"] == "user"} if name == "before" else {None: inputs["answer"]}
        if check.grade in ("shown", "partial") and not check.quote.strip():
            raise ValueError("Missing practice evidence")
        point = {"grade": check.grade, "evidence": None}
        if check.quote:
            key = str(check.message_id) if check.message_id else None
            body = bodies.get(key, "")
            start = body.find(check.quote)
            if not check.quote.strip() or start < 0 or body.find(check.quote, start+1) != -1:
                raise ValueError("Invalid practice evidence")
            point["evidence"] = {"message_id": key, "start": start, "end": start + len(check.quote)}
        elif check.message_id is not None:
            raise ValueError("Invalid practice evidence")
        result[name] = point
    return result
