"""Adopt an independently verified fresh compact-profile baseline.

The owner authorized a development reset. This tree provides no conversion from
format 33 or earlier; small forward migrations start at this exact schema.
"""

revision = "v2_0034"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    raise RuntimeError("v2_baseline_requires_verified_adoption")


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
