"""Keep a selected investment revision in one review per unchanged preview."""
from alembic import op

revision = "0042_review_selection_identity"
down_revision = "0041_investment_reviews"
branch_labels = depends_on = None


def upgrade():
    op.create_unique_constraint("uq_investment_submission_selection", "investment_review_submissions",
        ["workspace_id", "owner_id", "preview_hash"])


def downgrade():
    op.drop_constraint("uq_investment_submission_selection", "investment_review_submissions", type_="unique")
