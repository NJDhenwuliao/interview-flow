"""Offline evaluator. No provider SDK, API key, database or network access.

Usage: python -m backend.evaluation.extraction --validate-dataset
       python -m backend.evaluation.extraction --export-dataset
       python -m backend.evaluation.extraction --predictions FILE --split test
Predictions: {"metadata":{"model":...,"prompt_version":...},"items":[
  {"id":"test-01","result":{...},"usage":{"total_tokens":123},"latency_ms":456}]}
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from backend.modules.extraction.schemas import ExtractionResult, validate_evidence
from backend.evaluation.corpus import build_corpus, dataset_hash, DATASET_VERSION


def ratio(a, b):
    return a / b if b else None


def questions(result):
    return Counter(q["text"].strip() for c in result["cases"] for r in c["rounds"] for q in r["questions"])


def fields(result):
    entries = {}
    for ci, case in enumerate(result["cases"]):
        for key in ("company", "role", "employment", "recruitment", "candidate_experience", "required_experience", "salary"):
            entries[(ci, key)] = case[key]["value"]
        for ri, round_item in enumerate(case["rounds"]):
            for key in ("label", "interview_date"):
                entries[(ci, ri, key)] = round_item[key]["value"]
    return entries


def evaluate(rows, predictions):
    expected_ids = {r["id"] for r in rows}
    by_id = {}
    for item in predictions:
        if item.get("id") not in expected_ids or item["id"] in by_id:
            raise ValueError("predictions contain unknown or duplicate sample ids")
        by_id[item["id"]] = item
    matched = predicted = gold_count = invalid = missing = evidence_valid = successful = 0
    field_expected = field_correct = predicted_fields = ungrounded = 0
    tp = fp = fn = tn = 0
    tokens = 0
    measured_usage = 0
    latencies = []
    failures = []
    for row in rows:
        gold = row["expected"]
        gold_q = questions(gold)
        gold_count += sum(gold_q.values())
        gf = fields(gold)
        field_expected += sum(v is not None for v in gf.values())
        item = by_id.get(row["id"])
        result = None
        if item is None:
            missing += 1
            failures.append({"id": row["id"], "code": "MISSING_PREDICTION"})
        else:
            usage = item.get("usage") or {}
            value = usage.get("total_tokens") if isinstance(usage, dict) else None
            if type(value) is int and value >= 0:
                tokens += value; measured_usage += 1
            latency = item.get("latency_ms")
            if type(latency) in (int, float) and 0 <= latency < 86400000:
                latencies.append(latency)
            try:
                result = ExtractionResult.model_validate(item.get("result"))
                successful += 1
            except ValueError:
                invalid += 1
                failures.append({"id": row["id"], "code": "INVALID_SCHEMA"})
        positive = result.is_interview if result else False
        if gold["is_interview"]:
            tp += int(positive); fn += int(not positive)
        else:
            fp += int(positive); tn += int(not positive)
        if result is None:
            continue
        try:
            validate_evidence(result, row["source"])
            evidence_valid += 1
        except ValueError:
            failures.append({"id": row["id"], "code": "EVIDENCE_NOT_SUBSTRING"})
        output = result.model_dump(mode="json")
        pq = questions(output)
        predicted += sum(pq.values()); matched += sum((pq & gold_q).values())
        pf = fields(output)
        field_correct += sum(value is not None and pf.get(key) == value for key, value in gf.items())
        predicted_fields += sum(value is not None for value in pf.values())
        ungrounded += sum(value is not None and gf.get(key) is None for key, value in pf.items())
        if pq != gold_q:
            failures.append({"id": row["id"], "code": "QUESTION_TEXT_MISMATCH",
                             "missed": sum((gold_q-pq).values()), "extra": sum((pq-gold_q).values())})
    precision, recall = ratio(matched, predicted), ratio(matched, gold_count)
    return {
        "samples": len(rows), "prediction_schema_successes": successful, "missing": missing,
        "invalid_schema": invalid, "failure_rate": ratio(invalid+missing, len(rows)),
        "interview_classification": {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
                                    "precision": ratio(tp, tp+fp), "recall": ratio(tp, tp+fn)},
        "questions_strict_text": {"matched": matched, "predicted": predicted, "expected": gold_count,
            "precision": precision, "recall": recall,
            "f1": 2*matched/(predicted+gold_count) if predicted+gold_count else None},
        "nonnull_fields_positional": {"correct": field_correct, "expected": field_expected,
            "accuracy": ratio(field_correct, field_expected),
            "filled_when_gold_unknown": ungrounded, "predicted_nonnull": predicted_fields},
        "literal_evidence_pass_rate": ratio(evidence_valid, successful),
        "usage": {"total_reported_tokens": tokens if measured_usage else None, "samples_with_usage": measured_usage,
                  "mean_reported_latency_ms": ratio(sum(latencies), len(latencies)), "cost": None},
        "failures": failures,
        "limitations": ["题目按去首尾空格后的严格文本多重集匹配，不是语义准确率",
                       "分类字段按经历/轮次顺序对齐；重排会记错",
                       "证据连续子串通过不代表语义支持；未自动评分提问来源和题型",
                       "缺失/非法输出计失败；非面经样本的失败仍需结合failure_rate解读",
                       "合成标注尚未人工认证，指标不能作为真实模型能力结论"] }


def main():
    # Keep exported Chinese JSON UTF-8 on Windows, including redirected stdout.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test", "all"), default="test")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--validate-dataset", action="store_true")
    actions.add_argument("--export-dataset", action="store_true")
    actions.add_argument("--self-check", action="store_true", help="Gold-as-prediction harness check, NOT model evaluation")
    actions.add_argument("--predictions", type=Path)
    args = parser.parse_args()
    all_rows = build_corpus()
    rows = [r for r in all_rows if args.split == "all" or r["split"] == args.split]
    metadata = {"dataset_version": DATASET_VERSION, "dataset_sha256": dataset_hash(all_rows),
                "split": args.split, "human_verified": False}
    if args.export_dataset:
        report = metadata | {"samples": rows}
    elif args.validate_dataset:
        report = metadata | {"samples": len(rows), "schema_and_literal_evidence": "passed",
                             "notice": "Synthetic annotation draft; human review still required"}
    elif args.self_check:
        report = metadata | {"mode": "harness_self_check_NOT_model_quality",
            "metrics": evaluate(rows, [{"id": r["id"], "result": r["expected"]} for r in rows])}
    else:
        if args.predictions.stat().st_size > 10_000_000:
            raise SystemExit("Predictions file exceeds 10MB")
        value = json.loads(args.predictions.read_text(encoding="utf-8-sig"))
        if not isinstance(value, dict) or not isinstance(value.get("items"), list):
            raise SystemExit("Expected metadata + items JSON object")
        report = metadata | {"mode": "offline_predictions", "run_metadata": value.get("metadata", {}),
                             "metrics": evaluate(rows, value["items"])}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
