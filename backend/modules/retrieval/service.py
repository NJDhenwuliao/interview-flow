"""Version-pinned lexical preview. No network/model calls."""
from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.references.chunking import TOKENIZER_VERSION, tokens
from backend.modules.references.schemas import MAX_EVIDENCE_CHARS, MAX_EVIDENCE_CHUNKS
from backend.modules.library.service import get_question
from backend.modules.references.service import reference_detail, digest

RETRIEVAL_VERSION = "reference_lexical_v1"


def rank_candidates(candidates: dict, strategy: str) -> list[dict]:
    """Shared runtime/evaluation ranking; scores are ranks, not answer confidence."""
    if strategy not in ("keyword", "vector", "hybrid"):
        raise ValueError("Unknown retrieval strategy")
    branches = ("keyword", "vector") if strategy == "hybrid" else (strategy,)
    rows, scores = {}, {}
    for branch in branches:
        seen = set()
        for rank, row in enumerate(candidates.get(branch, []), 1):
            key = str(row["chunk_id"])
            if key in seen:
                continue
            seen.add(key)
            rows.setdefault(key, dict(row))
            scores[key] = scores.get(key, 0.0) + (1 / (60 + rank) if strategy == "hybrid" else float(row["score"]))
    ranked = sorted(rows, key=lambda key: (-scores[key], str(rows[key]["document_version_id"]),
                                          rows[key]["ordinal"], key))
    evidence, hashes, chars = [], set(), 0
    for key in ranked:
        row = rows[key]
        if row["content_hash"] in hashes or chars + len(row["body"]) > MAX_EVIDENCE_CHARS:
            continue
        hashes.add(row["content_hash"])
        chars += len(row["body"])
        evidence.append({**row, "score": scores[key], "label": f"E{len(evidence)+1}"})
        if len(evidence) == MAX_EVIDENCE_CHUNKS:
            break
    return evidence


def preview(c, qid, payload):
    question = get_question(c, qid)
    qversion = c.scalar(text("SELECT current_version_id FROM app.questions WHERE id=:id"), {"id": qid})
    sources = [reference_detail(c, rid) for rid in payload.reference_ids]
    eligible = [s for s in sources
                if (not payload.technology or s["metadata"].get("technology") == payload.technology)
                and (not payload.tech_version or s["metadata"].get("tech_version") == payload.tech_version)]
    query_tokens = tokens(question["title"]+" "+" ".join(question["topic_labels"]))[:120]
    rows = []
    if query_tokens and eligible:
        # Tokenizer emits letters/digits/Chinese and harmless punctuation only;
        # tsquery values are bound, never interpolated SQL.
        query = " | ".join("'" + t.replace("'", "''") + "'" for t in query_tokens)
        rows = c.execute(text("""SELECT r.id AS chunk_id,r.body,r.content_hash,r.source_char_start,r.source_char_end,
          v.id AS document_version_id,v.document_id,v.version_no,v.title_snapshot AS title,v.reference_metadata AS metadata,
          ts_rank_cd(r.search_terms,to_tsquery('simple',:query)) AS score
          FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
          JOIN app.document_versions v ON v.id=s.document_version_id
          WHERE v.id=ANY(CAST(:versions AS uuid[])) AND r.invalidated_at IS NULL
            AND r.tokenizer_version=:tokenizer AND r.search_terms @@ to_tsquery('simple',:query)
          ORDER BY score DESC,v.id,r.ordinal,r.id LIMIT 40"""),
          {"query": query, "versions": [s["version_id"] for s in eligible], "tokenizer": TOKENIZER_VERSION}).mappings().all()
    evidence, hashes, chars = [], set(), 0
    for row in rows:
        if row["content_hash"] in hashes or chars+len(row["body"]) > MAX_EVIDENCE_CHARS:
            continue
        hashes.add(row["content_hash"])
        chars += len(row["body"])
        evidence.append({**dict(row), "label": f"E{len(evidence)+1}"})
        if len(evidence) == MAX_EVIDENCE_CHUNKS:
            break
    value = {"question_id": qid, "question_version_id": qversion, "title": question["title"],
             "sources": [{"document_id": s["id"], "document_version_id": s["version_id"],
                          "version_no": s["version_no"], "title": s["title"]} for s in eligible],
             "constraints": {"technology": payload.technology, "tech_version": payload.tech_version},
             "evidence": evidence, "retrieval_version": RETRIEVAL_VERSION, "character_count": chars}
    value["preview_hash"] = digest(value)
    value["can_generate"] = bool(evidence)
    return value


class RetrievalService:
    def __init__(self, db):
        self.db = db

    def preview(self, token, qid, payload):
        with self.db.authenticated(token) as (c, _):
            return preview(c, qid, payload)
