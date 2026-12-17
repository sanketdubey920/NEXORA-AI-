"""NEXORA AI schema enhancements: nullable FKs for standalone interviews & resume deletion,
interview topic/bookmark fields, and conversation inspector state persistence.

Revision ID: 0002_nexora_enhancements
Revises: 0001_initial_schema
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_nexora_enhancements"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Allow job_applications resume FK to be nulled when a Master Resume is deleted
    #    while preserving archived tailored resumes & application history.
    op.alter_column(
        "job_applications",
        "selected_resume_version_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.drop_constraint(
        "job_applications_selected_resume_version_id_fkey",
        "job_applications",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "job_applications_selected_resume_version_id_fkey",
        "job_applications",
        "resume_versions",
        ["selected_resume_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint(
        "job_applications_approved_resume_version_id_fkey",
        "job_applications",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "job_applications_approved_resume_version_id_fkey",
        "job_applications",
        "resume_versions",
        ["approved_resume_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 2. Allow standalone interview_questions and interview_sessions without an application
    op.alter_column(
        "interview_questions",
        "application_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.add_column(
        "interview_questions",
        sa.Column("topic", sa.String(160), nullable=False, server_default="General"),
    )
    op.add_column(
        "interview_questions",
        sa.Column("is_saved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.alter_column(
        "interview_sessions",
        "application_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )

    # 3. Persist Contextual Inspector payload on conversations for instant restoration
    op.add_column(
        "conversations",
        sa.Column("active_inspector_payload", sa.JSON(), nullable=True),
    )

    # 4. Allow ON DELETE SET NULL on source_resume_version_id in immutability trigger
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_resume_version_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.extracted_content IS DISTINCT FROM OLD.extracted_content
               OR NEW.content_hash IS DISTINCT FROM OLD.content_hash
               OR NEW.version_type IS DISTINCT FROM OLD.version_type
               OR NEW.version_number IS DISTINCT FROM OLD.version_number THEN
                RAISE EXCEPTION 'resume_versions rows are immutable and cannot be updated.';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)


def downgrade() -> None:
    op.drop_column("conversations", "active_inspector_payload")
    op.alter_column(
        "interview_sessions",
        "application_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.drop_column("interview_questions", "is_saved")
    op.drop_column("interview_questions", "topic")
    op.alter_column(
        "interview_questions",
        "application_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.drop_constraint(
        "job_applications_approved_resume_version_id_fkey",
        "job_applications",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "job_applications_approved_resume_version_id_fkey",
        "job_applications",
        "resume_versions",
        ["approved_resume_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(
        "job_applications_selected_resume_version_id_fkey",
        "job_applications",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "job_applications_selected_resume_version_id_fkey",
        "job_applications",
        "resume_versions",
        ["selected_resume_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.alter_column(
        "job_applications",
        "selected_resume_version_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
