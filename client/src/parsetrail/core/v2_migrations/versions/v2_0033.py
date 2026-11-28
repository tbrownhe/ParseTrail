"""Adopt an independently validated existing format-33 profile as the baseline."""

revision = "v2_0033"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    raise RuntimeError("v2_baseline_requires_verified_adoption")


def downgrade():
    raise RuntimeError("v2_downgrade_not_supported")
