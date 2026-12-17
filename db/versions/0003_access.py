"""Store hashed API credentials and successful mutation receipts."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""CREATE TABLE api_keys (
        user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        digest bytea UNIQUE NOT NULL CHECK (octet_length(digest)=32)
    )""")
    op.execute("""CREATE TABLE receipts (
        actor uuid REFERENCES users(id) ON DELETE CASCADE,
        key text CHECK (length(key) BETWEEN 1 AND 128),
        fingerprint bytea NOT NULL,
        result jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(actor,key)
    )""")


def downgrade():
    op.execute("DROP TABLE receipts")
    op.execute("DROP TABLE api_keys")
