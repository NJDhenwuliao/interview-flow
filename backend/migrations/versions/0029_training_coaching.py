"""Ten-point training evaluation and durable improvement feedback; keep historical scales."""
from alembic import op
from sqlalchemy import text

revision = "0029_training_coaching"
down_revision = "0028_answer_learning_context"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.interview_evaluations
      ADD COLUMN score_scale integer NOT NULL DEFAULT 4 CHECK(score_scale IN (4,10)),
      ADD COLUMN overall_score numeric(3,1),
      ADD COLUMN overall_rationale text NOT NULL DEFAULT '' CHECK(length(overall_rationale)<=1500),
      ADD COLUMN shortcomings jsonb NOT NULL DEFAULT '[]'
        CHECK(jsonb_typeof(shortcomings)='array' AND jsonb_array_length(shortcomings)<=6
          AND octet_length(shortcomings::text)<=30000),
      ADD COLUMN improved_answer text NOT NULL DEFAULT '' CHECK(length(improved_answer)<=6000),
      ADD CHECK((score_scale=4 AND overall_score IS NULL) OR
        (score_scale=10 AND overall_score IS NOT NULL AND overall_score BETWEEN 0 AND 10
          AND length(btrim(overall_rationale))>0
          AND (overall_score>=8 OR (jsonb_array_length(shortcomings)>0 AND length(btrim(improved_answer))>0))))""")
    op.execute("""ALTER TABLE app.interview_assessments
      ADD COLUMN score_scale integer NOT NULL DEFAULT 4 CHECK(score_scale IN (4,10)),
      ADD COLUMN basis text NOT NULL DEFAULT 'legacy' CHECK(basis IN ('legacy','model_knowledge','reference','answer_text')),
      DROP CONSTRAINT interview_assessments_score_check,
      ADD CHECK(score BETWEEN 0 AND score_scale),
      ADD CHECK((score_scale=4 AND basis='legacy') OR (score_scale=10 AND basis<>'legacy'))""")
    # New columns inherit existing RLS/SELECT; no direct worker table grants.
    signature = "app.interview_worker_step(uuid,uuid,text,jsonb)"
    definition = op.get_bind().execute(text("SELECT pg_get_functiondef(CAST(:s AS regprocedure))"),
                                       {"s": signature}).scalar_one()
    start = definition.index(" ELSIF p_op='evaluation' THEN")
    end = definition.index(" ELSIF p_op='close' THEN", start)
    branch = definition[start:end]

    def replace(old, new):
        nonlocal branch
        if branch.count(old) != 1:
            raise RuntimeError("Unexpected prior evaluation publisher")
        branch = branch.replace(old, new)

    replace("   SELECT current_version_id INTO v FROM app.interview_answers WHERE item_id=s.current_item_id;", """
   IF a.result ? 'score_scale' THEN
     IF a.result->>'score_scale'<>'10' OR s.policy_version<>'training_policy_v1'
       OR jsonb_typeof(a.result->'overall_score') IS DISTINCT FROM 'number'
       OR (a.result->>'overall_score')::numeric NOT BETWEEN 0 AND 10
       OR (a.result->>'overall_score')::numeric<>round((a.result->>'overall_score')::numeric,1)
       OR jsonb_typeof(a.result->'overall_rationale') IS DISTINCT FROM 'string'
       OR length(btrim(a.result->>'overall_rationale')) NOT BETWEEN 1 AND 1500
       OR jsonb_typeof(a.result->'shortcomings') IS DISTINCT FROM 'array'
       OR jsonb_array_length(a.result->'shortcomings')>6
       OR jsonb_typeof(a.result->'improved_answer') IS DISTINCT FROM 'string'
       OR length(a.result->>'improved_answer')>6000
       OR ((a.result->>'overall_score')::numeric<8 AND
         (jsonb_array_length(a.result->'shortcomings')=0 OR length(btrim(a.result->>'improved_answer'))=0))
       OR jsonb_typeof(a.result->'assessments') IS DISTINCT FROM 'array'
       OR jsonb_array_length(a.result->'assessments')<>5
       OR (SELECT count(DISTINCT x->>'dimension') FROM jsonb_array_elements(a.result->'assessments') x)<>5
       OR a.result->>'suggested_action' NOT IN ('follow_up','next_question')
       THEN RAISE EXCEPTION 'Invalid ten-point coaching result'; END IF;
     FOR d IN SELECT value FROM jsonb_array_elements(a.result->'assessments') LOOP
       IF COALESCE(d->>'dimension','') NOT IN ('correctness','coverage','understanding','tradeoffs','expression')
         OR COALESCE(d->>'basis','') NOT IN ('model_knowledge','reference','answer_text')
         OR (d->>'dimension'='expression')<>(d->>'basis'='answer_text')
         OR jsonb_typeof(d->'references') IS DISTINCT FROM 'array'
         OR ((d->>'basis'='reference')<>(jsonb_array_length(d->'references')>0))
         OR (d->>'state'='scored' AND (jsonb_typeof(d->'score') IS DISTINCT FROM 'number'
           OR jsonb_typeof(d->'answer_evidence') IS DISTINCT FROM 'array'
           OR jsonb_array_length(d->'answer_evidence')=0))
         THEN RAISE EXCEPTION 'Invalid assessment basis'; END IF;
     END LOOP;
     FOR d IN SELECT value FROM jsonb_array_elements(a.result->'shortcomings') LOOP
       IF jsonb_typeof(d->'issue') IS DISTINCT FROM 'string' OR length(btrim(d->>'issue')) NOT BETWEEN 1 AND 500
         OR jsonb_typeof(d->'why') IS DISTINCT FROM 'string' OR length(btrim(d->>'why')) NOT BETWEEN 1 AND 800
         OR jsonb_typeof(d->'improvement') IS DISTINCT FROM 'string' OR length(btrim(d->>'improvement')) NOT BETWEEN 1 AND 1000
         THEN RAISE EXCEPTION 'Invalid improvement feedback'; END IF;
     END LOOP;
   END IF;
   SELECT current_version_id INTO v FROM app.interview_answers WHERE item_id=s.current_item_id;""")
    replace("rubric_version,limitations,action,follow_up) VALUES", """rubric_version,limitations,action,follow_up,score_scale,overall_score,overall_rationale,shortcomings,improved_answer) VALUES""")
    replace("item_id=s.current_item_id),s.rubric_version,", """item_id=s.current_item_id),
     CASE WHEN a.result->>'score_scale'='10' THEN 'training_rubric_v2' ELSE s.rubric_version END,""")
    replace("COALESCE(a.result->>'follow_up','')) RETURNING * INTO e;", """COALESCE(a.result->>'follow_up',''),
     COALESCE((a.result->>'score_scale')::integer,4),(a.result->>'overall_score')::numeric,
     COALESCE(a.result->>'overall_rationale',''),COALESCE(a.result->'shortcomings','[]'),
     COALESCE(a.result->>'improved_answer','')) RETURNING * INTO e;""")
    replace("dimension,state,score,rationale,uncertainty)", "dimension,state,score,rationale,uncertainty,score_scale,basis)")
    replace("d->>'uncertainty') RETURNING id INTO aid;", """d->>'uncertainty',e.score_scale,
       CASE WHEN e.score_scale=10 THEN d->>'basis' ELSE 'legacy' END) RETURNING id INTO aid;""")
    op.execute(definition[:start] + branch + definition[end:])


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
