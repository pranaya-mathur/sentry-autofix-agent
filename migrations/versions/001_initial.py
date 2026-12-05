"""initial schema

Revision ID: 001
Revises:
Create Date: 2026-03-06
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Tables are created via SQLAlchemy metadata in FIXTURE/dev;
    # this revision documents the canonical schema for Postgres deployments.
    bind = op.get_bind()
    from app.persistence.models import Base

    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    from app.persistence.models import Base

    Base.metadata.drop_all(bind=bind)
