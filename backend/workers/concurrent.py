"""Bounded fair lanes over durable, leased PostgreSQL jobs."""
import logging
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

logger = logging.getLogger("interviewflow.workers")


def run_lanes(processors, pending):
    # One in-flight activation per lane. Distinct worker DB connections, existing
    # SQL leases, epoch fencing and per-call budgets still decide what can run.
    with ThreadPoolExecutor(max_workers=len(processors), thread_name_prefix="model-job") as pool:
        futures = {pool.submit(fn): index for index, fn in enumerate(processors)}
        while True:
            completed, _ = wait(futures, timeout=0.5, return_when=FIRST_COMPLETED)
            idle = []
            for future in completed:
                index = futures.pop(future)
                try:
                    worked = future.result()
                except Exception:
                    logger.error("background_activation_failed; no automatic model retry")
                    worked = False
                if worked:
                    futures[pool.submit(processors[index])] = index
                else:
                    idle.append(index)
            # Avoid occupying every connection with empty claim polling.
            if idle:
                if not futures:
                    pending()
                else:
                    wait(futures, timeout=0.5, return_when=FIRST_COMPLETED)
                for index in idle:
                    futures[pool.submit(processors[index])] = index
