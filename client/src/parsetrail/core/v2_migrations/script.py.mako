"""${message}"""

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade():
    ${upgrades if upgrades else "raise NotImplementedError('Review the forward migration and exact target fingerprint')"}


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
