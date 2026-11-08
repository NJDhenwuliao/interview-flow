from datetime import date, datetime, timezone
from itertools import product
import unittest
from uuid import uuid4
from pydantic import ValidationError
from backend.modules.learning.scheduler import next_interval, schedule
from backend.modules.learning.schemas import StateInput, NoteCreate, ReviewComplete
from backend.modules.interviews.schemas import InterviewScope


class LearningRulesTests(unittest.TestCase):
    def test_recall_and_three_state_hint(self):
        for grade, hint, streak in product(("not_recalled","partial","independent"), (True,False,None), range(6)):
            next_streak, days = next_interval(streak, grade, hint)
            if grade == "independent" and hint is False:
                self.assertEqual(next_streak, min(streak+1,5))
                self.assertEqual(days, (1,3,7,14,30)[next_streak-1])
            else:
                self.assertEqual((next_streak,days),(0,1))

    def test_dates_timezone_dst_and_server_time(self):
        now = datetime(2026,10,2,18,tzinfo=timezone.utc)  # Oct 3 in Shanghai.
        self.assertEqual(schedule(now,"Asia/Shanghai",interval=1),
                         datetime(2026,10,4,1,tzinfo=timezone.utc))
        dst = datetime(2026,3,7,18,tzinfo=timezone.utc)
        self.assertEqual(schedule(dst,"America/New_York",interval=1),
                         datetime(2026,3,8,13,tzinfo=timezone.utc))
        self.assertEqual(schedule(now,"Asia/Shanghai"),now)
        for day in (date(2026,10,3),date(2027,10,4)):
            with self.assertRaises(ValueError): schedule(now,"Asia/Shanghai",day)
        with self.assertRaises(ValueError): schedule(datetime(2026,1,1),"UTC")

    def test_inputs_and_bounded_question_scope(self):
        v=uuid4()
        with self.assertRaises(ValidationError): StateInput(row_version=0,question_version_id=v)
        for body in ("", " ", "x\0x"):
            with self.assertRaises(ValidationError): NoteCreate(question_id=v,question_version_id=v,body=body)
        with self.assertRaises(ValidationError): ReviewComplete(row_version=1,task_row_version=1,recall_grade="independent")
        for ids in ([],[v,v],[uuid4() for _ in range(201)]):
            with self.assertRaises(ValidationError): InterviewScope(question_ids=ids)
        with self.assertRaises(ValidationError): InterviewScope(question_id=v,question_ids=[v])
