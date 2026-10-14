"""Publish one reviewed extraction atomically into existing domain tables.

Each occurrence initially gets its own canonical question. Semantic merging is
deliberately not performed here. Raw salary/date/experience facts remain in the
versioned evidence snapshot until normalization is implemented.
"""

import hashlib
import json
from uuid import uuid4

from sqlalchemy import text
from backend.modules.library.service import initial_classification


def publish(c, job, result, source, is_demo):
    common = {"workspace": job["workspace_id"], "owner": job["owner_user_id"],
              "job": job["id"], "document_version": job["document_version_id"]}

    def insert(table, fields, values):
        # Identifiers and field names come only from literals in this module.
        params = common | values
        columns = ["workspace_id", "extraction_job_id", *fields]
        bindings = [":workspace", ":job", *[f":{field}" for field in fields]]
        return c.scalar(text(f"INSERT INTO app.{table} ({','.join(columns)}) "
                             f"VALUES ({','.join(bindings)}) RETURNING id"), params)

    def set_version(table, parent, version):
        c.execute(text(f"UPDATE app.{table} SET current_version_id=:version WHERE id=:id"),
                  {"id": parent, "version": version})

    def version(table, parent_key, parent_id, values):
        data = {parent_key: parent_id, "version_no": 1, "created_by": job["owner_user_id"],
                "content_hash": hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest(),
                **values}
        return insert(table, list(data), data)

    # Unique parse generation even for two attempts on the same source version.
    parse_revision = c.scalar(text("""SELECT COALESCE(max(parse_revision),0)+1 FROM app.document_segments
        WHERE document_version_id=:id"""), {"id": job["document_version_id"]})
    ordinal = 0
    question_ids = []
    for case in result.cases:
        profile = insert("target_profiles", ["owner_user_id", "profile_kind"], {
            "owner_user_id": job["owner_user_id"], "profile_kind": "reported_job"})
        # extensions is JSONB; use explicit cast rather than driver inference.
        snapshot = json.dumps({"schema_version": 1, "evidence_fields": case.model_dump(exclude={"rounds"})}, ensure_ascii=False)
        pv = c.scalar(text("""INSERT INTO app.target_profile_versions
            (workspace_id,extraction_job_id,profile_id,version_no,created_by,content_hash,
             company_raw,role_raw,employment_kind,origin_kind,extensions)
            VALUES (:workspace,:job,:profile,1,:owner,:hash,:company,:role,:employment,
                    'extraction_review',CAST(:snapshot AS jsonb)) RETURNING id"""), common | {
                "profile": profile, "hash": hashlib.sha256(snapshot.encode()).hexdigest(),
                "company": case.company.value, "role": case.role.value,
                "employment": case.employment.value or "unknown", "snapshot": snapshot})
        set_version("target_profiles", profile, pv)
        case_id = insert("real_interview_cases", ["status", "is_demo"], {"status": "approved", "is_demo": is_demo})
        cv = version("real_interview_case_versions", "case_id", case_id, {"target_profile_version_id": pv})
        set_version("real_interview_cases", case_id, cv)
        for round_item in case.rounds:
            round_id = insert("real_interview_rounds", ["case_id", "status", "round_resolution_state"], {
                "case_id": case_id, "status": "approved",
                "round_resolution_state": "identified" if round_item.label.value else "unspecified"})
            rv = version("real_interview_round_versions", "round_id", round_id, {
                "round_label_raw": round_item.label.value,
                "notes": json.dumps({"interview_date": round_item.interview_date.model_dump()}, ensure_ascii=False)})
            set_version("real_interview_rounds", round_id, rv)
            link = insert("round_source_links", ["round_id", "document_version_id", "relation_kind", "review_state"], {
                "round_id": round_id, "document_version_id": job["document_version_id"],
                "relation_kind": "uncertain", "review_state": "approved"})
            for question in round_item.questions:
                start = source.index(question.evidence)
                image_segment = c.execute(text("""SELECT asset_id,page_no FROM app.document_segments
                  WHERE document_version_id=:v AND parser_version='image-transcription-v1'
                    AND char_start<=:start AND char_end>=:end ORDER BY segment_no LIMIT 1"""),
                  {"v": job["document_version_id"], "start": start, "end": start + len(question.evidence)}).mappings().first()
                segment = insert("document_segments", [
                    "document_version_id", "parser_version", "parse_revision", "segment_no",
                    "text_content", "char_start", "char_end", "asset_id", "page_no"], {
                    "document_version_id": job["document_version_id"], "parser_version": "reviewed-extraction-v1",
                    "parse_revision": parse_revision, "segment_no": ordinal, "text_content": question.evidence,
                    "char_start": start, "char_end": start + len(question.evidence),
                    "asset_id": image_segment["asset_id"] if image_segment else None,
                    "page_no": image_segment["page_no"] if image_segment else None})
                ordinal += 1
                occurrence = insert("question_occurrences", [
                    "round_id", "source_link_id", "document_version_id", "segment_id",
                    "sub_index", "raw_question", "question_origin", "review_state"], {
                    "round_id": round_id, "source_link_id": link, "document_version_id": job["document_version_id"],
                    "segment_id": segment, "sub_index": 0, "raw_question": question.text,
                    "question_origin": question.origin, "review_state": "approved"})
                qid = insert("questions", ["display_code", "owner_user_id", "status"], {
                    "display_code": f"Q-{uuid4().hex}", "owner_user_id": job["owner_user_id"], "status": "approved"})
                initial_classification(c, job, occurrence, case)
                qv = version("question_versions", "question_id", qid, {
                    "title": question.text, "question_kind": question.kind, "review_state": "approved"})
                set_version("questions", qid, qv)
                insert("occurrence_question_links", [
                    "occurrence_id", "question_workspace_id", "question_id", "question_version_id",
                    "decision_method", "status", "reviewed_by"], {
                    "occurrence_id": occurrence, "question_workspace_id": job["workspace_id"],
                    "question_id": qid, "question_version_id": qv, "decision_method": "manual",
                    "status": "accepted", "reviewed_by": job["owner_user_id"]})
                question_ids.append(qid)
    return question_ids
