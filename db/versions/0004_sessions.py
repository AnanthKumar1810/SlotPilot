"""Persist actor-scoped conversations and ordered execution history."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""CREATE TABLE chat_sessions (
        id uuid PRIMARY KEY,
        actor uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        state jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(state)='object'),
        last_turn bigint NOT NULL DEFAULT 0,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE(actor,id)
    )""")
    op.execute("""CREATE TABLE chat_turns (
        actor uuid NOT NULL,
        session_id uuid NOT NULL,
        turn_no bigint NOT NULL,
        request_id uuid NOT NULL,
        message text NOT NULL,
        approval jsonb,
        response jsonb,
        started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        lease_until timestamptz NOT NULL DEFAULT clock_timestamp() + interval '90 seconds',
        finished_at timestamptz,
        PRIMARY KEY(actor,session_id,turn_no),
        FOREIGN KEY(actor,session_id) REFERENCES chat_sessions(actor,id) ON DELETE CASCADE,
        CHECK ((response IS NULL) = (finished_at IS NULL))
    )""")
    op.execute("""CREATE INDEX chat_request_history
                  ON chat_turns(actor,request_id,turn_no DESC)""")
    op.execute("""CREATE UNIQUE INDEX chat_active_turn
                  ON chat_turns(actor,session_id) WHERE finished_at IS NULL""")


def downgrade():
    op.execute("DROP TABLE chat_turns")
    op.execute("DROP TABLE chat_sessions")
