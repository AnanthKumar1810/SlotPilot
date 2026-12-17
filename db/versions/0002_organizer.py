"""Require a matching reservation at commit, even for direct SQL writes."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("""ALTER TABLE appointments ADD CONSTRAINT organizer_reserved
        FOREIGN KEY (id, organizer_id) REFERENCES reservations(appointment_id, user_id)
        DEFERRABLE INITIALLY DEFERRED""")


def downgrade():
    op.execute("ALTER TABLE appointments DROP CONSTRAINT organizer_reserved")
