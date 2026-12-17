"""Enforce one active reservation per user and time slot."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email text UNIQUE NOT NULL CHECK (btrim(email) <> ''),
            timezone text NOT NULL DEFAULT 'UTC' CHECK (btrim(timezone) <> '')
        )
    """)
    op.execute("""
        CREATE TABLE appointments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organizer_id uuid NOT NULL REFERENCES users(id),
            title text NOT NULL CHECK (btrim(title) <> ''),
            starts_at timestamptz NOT NULL,
            ends_at timestamptz NOT NULL,
            cancelled boolean NOT NULL DEFAULT false,
            CHECK (isfinite(starts_at) AND starts_at < ends_at AND isfinite(ends_at)),
            UNIQUE (id, starts_at, ends_at, cancelled)
        )
    """)
    op.execute(
        "CREATE INDEX appointments_owner ON appointments (organizer_id, starts_at)"
    )
    # Singleton UUID ranges overlap exactly when the IDs match. PostgreSQL
    # supports range GiST indexes without installing a database extension.
    op.execute("CREATE TYPE slotpilot_uuid_range AS RANGE (subtype = uuid)")
    op.execute("""
        CREATE TABLE reservations (
            appointment_id uuid NOT NULL,
            user_id uuid NOT NULL REFERENCES users(id),
            starts_at timestamptz NOT NULL,
            ends_at timestamptz NOT NULL,
            cancelled boolean NOT NULL DEFAULT false,
            PRIMARY KEY (appointment_id, user_id),
            FOREIGN KEY (appointment_id, starts_at, ends_at, cancelled)
                REFERENCES appointments (id, starts_at, ends_at, cancelled)
                ON UPDATE CASCADE ON DELETE CASCADE,
            CONSTRAINT no_overlapping_reservations EXCLUDE USING gist (
                slotpilot_uuid_range(user_id, user_id, '[]') WITH &&,
                tstzrange(starts_at, ends_at, '[)') WITH &&
            ) WHERE (NOT cancelled)
        )
    """)
    op.execute("CREATE INDEX reservations_user ON reservations (user_id, starts_at)")


def downgrade():
    op.execute("DROP TABLE reservations")
    op.execute("DROP TYPE slotpilot_uuid_range")
    op.execute("DROP TABLE appointments")
    op.execute("DROP TABLE users")
