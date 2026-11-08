"""Read-only training failure counters; never output prompts, answers or credentials."""
import json
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from backend.infrastructure.database.migration_config import database_url


def main():
    engine = create_engine(database_url(), hide_parameters=True, poolclass=NullPool)
    try:
        with engine.begin() as c:
            c.execute(text("SET TRANSACTION READ ONLY"))
            c.execute(text("SET LOCAL statement_timeout='5s'"))
            rows = c.execute(text("""SELECT error_code,count(*) AS count,
              min((usage->>'completion_tokens')::bigint) AS min_output_tokens,
              max((usage->>'completion_tokens')::bigint) AS max_output_tokens
              FROM app.interview_invocations WHERE status IN ('failed','outcome_unknown')
              AND created_at>now()-interval '14 days' GROUP BY error_code ORDER BY error_code""")).mappings().all()
            print(json.dumps({"training_failure_counters": [dict(r) for r in rows]}, ensure_ascii=False))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
