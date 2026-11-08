"""Server-derived, paragraph-aware selection context; no private client messages."""
from alembic import op
from sqlalchemy import text

revision = "0027_study_context"
down_revision = "0026_general_answers"
branch_labels = None
depends_on = None


def upgrade():
    # Pure text helper, no table access, invoker rights. Positions are code points.
    op.execute("""CREATE FUNCTION app.study_context_window(body text,first_cp integer,last_cp integer)
      RETURNS text LANGUAGE plpgsql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
      DECLARE first_pos integer; last_pos integer; prefix text; suffix text; boundary integer;
      BEGIN
        IF first_cp<0 OR last_cp<=first_cp OR last_cp>length(body) OR last_cp-first_cp>600
          THEN RAISE EXCEPTION 'SELECTION_INVALID'; END IF;
        first_pos=GREATEST(1,first_cp-900+1); last_pos=LEAST(length(body),last_cp+900);
        prefix=substring(body FROM first_pos FOR first_cp-first_pos+1);
        boundary=strpos(reverse(prefix),E'\n\n');
        IF boundary>0 THEN first_pos=first_cp-boundary+2; END IF;
        suffix=substring(body FROM last_cp+1 FOR last_pos-last_cp);
        boundary=strpos(suffix,E'\n\n');
        IF boundary>0 THEN last_pos=last_cp+boundary-1; END IF;
        RETURN substring(body FROM first_pos FOR last_pos-first_pos+1);
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.study_context_window(text,integer,integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.study_context_window(text,integer,integer) TO interviewflow_auth_executor")
    c = op.get_bind()
    definition = c.scalar(text("SELECT pg_get_functiondef('app.study_write(text,uuid,jsonb,uuid,text)'::regprocedure)"))
    old = "surroundings:=substring(whole_text FROM GREATEST(1,(p->>'start_cp')::integer-700) FOR 2000);"
    new = """surroundings:=app.study_context_window(whole_text,(p->>'start_cp')::integer,(p->>'end_cp')::integer);
     IF sec IS NOT NULL THEN
       surroundings:='所在答案段落：'||COALESCE((SELECT left(title,120) FROM app.answer_sections WHERE id=sec),'')
         ||E'\\n'||surroundings;
     END IF;"""
    if definition.count(old) != 1:
        raise RuntimeError("Unexpected study_write definition")
    op.execute(definition.replace(old,new))
    # New jobs are attributable to the prompt that treats the selection as focus.
    op.execute("ALTER TABLE app.study_jobs ALTER COLUMN prompt_version SET DEFAULT 'study_v2'")
    definition = c.scalar(text("SELECT pg_get_functiondef('app.mark_study_started(uuid,uuid)'::regprocedure)"))
    old = "'mode',p.mode,'context',jsonb_build_object"
    if definition.count(old) != 1:
        raise RuntimeError("Unexpected mark_study_started definition")
    op.execute(definition.replace(old,"'prompt_version',j.prompt_version,"+old))


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
