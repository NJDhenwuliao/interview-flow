"""Deterministic Unicode offsets and dependency-free lexical baseline.

Chinese bigrams + a small explicit technical vocabulary, NOT semantic retrieval.
Positions count Unicode code points in the normalized immutable document.
"""
import re

CHUNKING_VERSION = "reference_blocks_v1"
TOKENIZER_VERSION = "technical_bigram_v1"
TERMS = ("数据库", "事务", "隔离", "索引", "死锁", "缓存", "并发", "线程", "进程",
         "检索", "向量", "模型", "引用", "权限", "重试", "幂等", "一致性", "持久化")


def tokens(body: str) -> list[str]:
    result = set(re.findall(r"[a-z0-9][a-z0-9_.+-]*", body.lower()))
    for run in re.findall(r"[\u3400-\u9fff]+", body):
        result.update(run[i:i+2] for i in range(len(run)-1))
        if len(run) == 1:
            result.add(run)
    result.update(term for term in TERMS if term in body)
    return sorted(result)


def split_reference(body: str, limit: int = 1800) -> list[dict]:
    # Blank lines/headings delimit blocks, except inside fenced code.
    blocks, start, pos, fence = [], 0, 0, None
    for line in body.splitlines(keepends=True):
        stripped = line.lstrip()
        marker = re.match(r"(`{3,}|~{3,})", stripped)
        if marker:
            current = marker.group(1)
            if fence is None:
                if pos > start:
                    blocks.append((start, pos, False))
                start, fence = pos, current
            elif current[0] == fence[0] and len(current) >= len(fence):
                blocks.append((start, pos+len(line), True))
                start, fence = pos+len(line), None
        elif fence is None and (not stripped.strip() or stripped.startswith("#")) and pos > start:
            blocks.append((start, pos, False))
            start = pos
        pos += len(line)
    if start < len(body):
        blocks.append((start, len(body), fence is not None))
    compact = []
    for begin, end, code in blocks:
        if compact and not code and not compact[-1][2] and end-compact[-1][0] <= limit:
            compact[-1] = (compact[-1][0], end, False)
        else:
            compact.append((begin, end, code))
    result = []
    for begin, end, code in compact:
        for offset in range(begin, end, limit):
            stop = min(end, offset+limit)
            text = body[offset:stop]
            if text.strip():
                result.append({"start": offset, "end": stop, "body": text, "code": code})
    # Pathological tiny fenced blocks must not create thousands of SQL writes.
    if len(result) > 80:
        raise ValueError("资料结构过于碎片化，请分成多份资料（每份最多80个片段）")
    return result
