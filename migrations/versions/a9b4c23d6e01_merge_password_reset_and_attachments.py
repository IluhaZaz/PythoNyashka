"""Merge password reset and attachment migrations; allow repeated reset codes.

Revision ID: a9b4c23d6e01
Revises: 1f4065bb37aa, b7d2a11c4e5f
Create Date: 2026-12-14
"""
from alembic import op

revision: str = "a9b4c23d6e01"
down_revision: tuple[str, str] = ("1f4065bb37aa", "b7d2a11c4e5f")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "password_reset_codes_code_hash_key",
        "password_reset_codes",
        schema="auth",
        type_="unique",
    )


def downgrade() -> None:
    op.create_unique_constraint(
        "password_reset_codes_code_hash_key",
        "password_reset_codes",
        ["code_hash"],
        schema="auth",
    )
