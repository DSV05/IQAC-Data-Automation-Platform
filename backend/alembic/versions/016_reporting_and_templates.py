"""Shared template headers, report provenance, and upload audit references."""
from alembic import op
import sqlalchemy as sa

revision = "016_reporting_and_templates"
down_revision = "015_excel_template_binding"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("template_headers", sa.Column("entity", sa.String(50), primary_key=True),
                    sa.Column("labels", sa.JSON(), nullable=False))
    op.add_column("audit_logs", sa.Column("upload_job_id", sa.Uuid(), nullable=True))
    op.create_index("ix_audit_logs_upload_job", "audit_logs", ["upload_job_id"])
    op.add_column("report_generation_logs", sa.Column("provenance", sa.JSON(), nullable=True))
    op.add_column("report_generation_logs", sa.Column("final_file", sa.LargeBinary(), nullable=True))


def downgrade():
    op.drop_column("report_generation_logs", "final_file")
    op.drop_column("report_generation_logs", "provenance")
    op.drop_index("ix_audit_logs_upload_job", table_name="audit_logs")
    op.drop_column("audit_logs", "upload_job_id")
    op.drop_table("template_headers")
