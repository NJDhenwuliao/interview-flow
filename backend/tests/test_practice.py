import unittest
from uuid import uuid4

from backend.modules.practice.criteria import assess_result, clean_proposals


class PracticeContractTests(unittest.TestCase):
    def setUp(self):
        self.question = {"id": uuid4(), "role": "assistant", "body": "数据库已提交，删缓存失败怎么办？"}
        self.answer = {"id": uuid4(), "role": "user", "body": "先更新数据库，再删缓存。", "intent": "answer"}
        self.payload = {"messages": [self.question, self.answer]}
        self.candidate = {"question_id": self.question["id"], "message_id": self.answer["id"],
                          "quote": "先更新数据库", "criterion": "recovery"}

    def test_unasked_unanswered_and_later_answer_do_not_create_suggestions(self):
        self.assertEqual(len(clean_proposals([self.candidate], self.payload)), 1)
        self.assertEqual(clean_proposals([{**self.candidate, "criterion": "tradeoff"}], self.payload), [])
        self.assertEqual(clean_proposals([{**self.candidate, "quote": "并不存在的内容"}], self.payload), [])
        self.answer["intent"] = "clarify"
        self.assertEqual(clean_proposals([self.candidate], self.payload), [])
        self.answer["intent"] = "answer"
        self.payload["messages"] += [{"id": uuid4(), "role": "assistant", "body": "一直失败呢？"},
                                     {"id": uuid4(), "role": "user", "body": "将失效事件持久化，失败则告警并降级。"}]
        self.assertEqual(clean_proposals([self.candidate], self.payload), [])

    def test_compare_quotes_must_come_from_corresponding_answer(self):
        result = {"before": {"grade": "missing"}, "after": {"grade": "partial", "quote": "按退避策略重试"},
                  "feedback": "你说明了如何重试。", "next_step": "交代耗尽后怎么处理。", "sample": "我会设定重试上限。"}
        data = {"baseline": [self.question, self.answer], "answer": "我会按退避策略重试。"}
        self.assertEqual(assess_result(result, data)["after"]["evidence"]["start"], 2)
        result["after"]["quote"] = self.answer["body"]
        with self.assertRaises(ValueError):
            assess_result(result, data)
        result["before"] = {"grade": "shown", "message_id": self.question["id"], "quote": self.question["body"]}
        with self.assertRaises(ValueError):
            assess_result(result, data)
