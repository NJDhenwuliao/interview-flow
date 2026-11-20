import unittest
from threading import Barrier, Lock
from backend.workers.concurrent import run_lanes


class WorkerConcurrencyTests(unittest.TestCase):
    def test_independent_durable_lanes_can_make_progress_together(self):
        barrier, lock = Barrier(3,timeout=2), Lock()
        completed=[]
        def process():
            with lock:
                if len(completed)>=3:
                    raise KeyboardInterrupt()
            barrier.wait()
            with lock:
                completed.append(True)
            return False
        def stop():
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            run_lanes([process,process,process],stop)
        self.assertEqual(len(completed),3)
