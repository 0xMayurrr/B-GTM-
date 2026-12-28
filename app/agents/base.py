"""Base class for ONEBOX GTM agents."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..services import log_activity


class BaseAgent:
    name: str = "base"

    def log(self, db: Session, campaign_id: str, message: str, level: str = "info") -> None:
        log_activity(db, campaign_id, level, f"[{self.name}] {message}")
