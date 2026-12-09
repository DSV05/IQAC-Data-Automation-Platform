"""add report_type and is_active to excel_templates

Lets an uploaded Excel Auto-Fill template stand in for the Report
Generator's built-in NIRF/NAAC/AISHE workbook — so a layout change is a
re-upload, not a code change. See app/utils/nirf_template.py and
app/services/reports.py for how this is consumed.

Revision ID: 015_excel_template_binding
Revises: 014_student_phd_fields
Create Date: 2026-09-22
"""
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op

revision: str = "015_excel_template_binding"
down_revision: Union[str, None] = "014_student_phd_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("excel_templates", sa.Column("report_type", sa.String(20), nullable=True))
    op.add_column(
        "excel_templates",
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="false"),
    )
    op.create_index("ix_excel_templates_report_type", "excel_templates", ["report_type"])


def downgrade() -> None:
    op.drop_index("ix_excel_templates_report_type", table_name="excel_templates")
    op.drop_column("excel_templates", "is_active")
    op.drop_column("excel_templates", "report_type")