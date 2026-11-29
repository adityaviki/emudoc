"""Keep the models and keys chosen on the Administration page.

Revision 3212a2c1af29, written 2026-11-29.

The owner asked on 2026-11-29 that the owners and admins choose the models and give
the providers' keys on the Administration page, without a restart (app/choices.py), a setting in
the environment winning. `model_choices` holds a model for each of the four settings that name
one, `provider_keys` a key for each provider that takes one, encrypted for its row
(PROVIDER_KEYS in app/encrypted.py). The log's actions, a check constraint, gain
`model_chosen`, `provider_key_set` and `provider_key_removed`.

Going back drops both tables and the rows of those actions, which the older constraint refuses;
the environment's settings name the models again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3212a2c1af29"
down_revision: str | None = "edb6272a25ad"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EARLIER_ACTIONS = (
    "'sign_up', 'sign_in', 'sign_in_failed', 'sign_in_paused', 'sign_out', 'session_revoked', "
    "'other_sessions_revoked', 'password_changed', 'password_reset_requested', "
    "'password_reset', 'profile_changed', 'email_change_requested', 'email_changed', "
    "'mfa_enabled', 'mfa_disabled', 'account_exported', 'terms_accepted', "
    "'account_deletion_requested', 'account_deletion_cancelled', 'account_purged', "
    "'support_access_granted', 'support_access_revoked', 'support_session_started', "
    "'support_session_ended', 'role_changed', 'plan_changed', 'seats_changed', "
    "'entitlements_changed', 'checkout_started', 'subscription_changed', "
    "'subscription_cancelled', 'cancellation_withdrawn', 'payment_failed', 'pack_bought', "
    "'organization_created', 'organization_renamed', 'organization_deletion_requested', "
    "'organization_deletion_cancelled', 'settings_changed', 'flag_changed', 'audit_exported', "
    "'api_key_created', 'api_key_rolled', 'api_key_revoked', 'webhook_created', "
    "'webhook_changed', 'webhook_rolled', 'webhook_deleted', 'ownership_transferred', "
    "'invitation_sent', 'invitation_revoked', 'invitation_accepted', 'joining_changed', "
    "'member_joined', 'member_left', 'member_removed', 'project_access_changed', "
    "'project_exported', 'template_created', 'template_changed', 'template_deleted', "
    "'fact_checked', 'fact_corrected', 'fact_check_removed', 'facts_exported', "
    "'cross_check_created', 'cross_check_changed', 'cross_check_deleted', 'cross_checks_run', "
    "'check_report_requested', 'check_run_deleted', 'automation_created', "
    "'automation_changed', 'automation_deleted', 'question_set_created', "
    "'question_set_changed', 'question_set_deleted', 'question_set_run', "
    "'question_report_deleted', 'filing_rule_created', 'filing_rule_changed', "
    "'filing_rule_deleted', 'draft_created', 'draft_changed', 'draft_deleted', "
    "'draft_exported', 'draft_template_created', 'draft_template_changed', "
    "'draft_template_deleted', 'mailbox_created', 'mailbox_changed', 'mailbox_deleted', "
    "'connector_created', 'connector_changed', 'connector_deleted', 'project_deleted', "
    "'project_restored', 'project_purged', 'sample_added', 'folder_deleted', "
    "'folder_restored', 'folder_purged', 'document_uploaded', 'document_version_uploaded', "
    "'document_downloaded', 'document_deleted', 'document_restored', 'document_purged', "
    "'document_quarantined', 'document_requeued', 'document_review_changed', "
    "'document_assigned', 'share_link_created', 'share_link_revoked', 'share_link_viewed', "
    "'share_link_downloaded', 'chat_shared', 'chat_unshared', 'chat_exported', "
    "'answer_exported', 'chat_deleted', 'chat_restored', 'chat_purged', 'comment_added', "
    "'comment_deleted', 'thread_resolved', 'thread_reopened', 'database_restored', "
    "'my_file_added', 'my_file_version_added', 'my_file_renamed', 'my_file_deleted', "
    "'my_file_downloaded', 'my_file_copied', 'reset_link_made'"
)
OLD_ACTIONS = (
    f"{EARLIER_ACTIONS}, 'provider_switched', 'email_link_made', 'my_folder_created', "
    "'my_folder_renamed', 'my_folder_deleted', 'my_file_moved'"
)
NEW_ACTIONS = f"{OLD_ACTIONS}, 'model_chosen', 'provider_key_set', 'provider_key_removed'"


def upgrade() -> None:
    op.create_table(
        "model_choices",
        sa.Column("variable", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column(
            "chosen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "variable IN ('INDEX_MODEL', 'AGENT_MODEL', 'INDEX_FALLBACK_MODEL', "
            "'AGENT_FALLBACK_MODEL')",
            name="ck_model_choices_variable",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("model_choices_user_id_fkey"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("variable", name=op.f("model_choices_pkey")),
    )
    op.create_table(
        "provider_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("api_key", sa.Text(), nullable=False),
        sa.Column("paid_tier", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "provider IN ('google', 'anthropic', 'openai', 'openrouter')",
            name="ck_provider_keys_provider",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("provider_keys_user_id_fkey"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("provider_keys_pkey")),
        sa.UniqueConstraint("provider", name=op.f("provider_keys_provider_key")),
    )
    _allow(NEW_ACTIONS)


def downgrade() -> None:
    op.execute(
        "DELETE FROM audit_events "
        "WHERE action IN ('model_chosen', 'provider_key_set', 'provider_key_removed')"
    )
    _allow(OLD_ACTIONS)
    op.drop_table("provider_keys")
    op.drop_table("model_choices")


def _allow(values: str) -> None:
    op.drop_constraint("ck_audit_events_action", "audit_events", type_="check")
    op.create_check_constraint("ck_audit_events_action", "audit_events", f"action IN ({values})")
