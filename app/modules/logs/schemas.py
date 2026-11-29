from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel


class AuditLogOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    actor_id: str | None
    action: str
    entity_type: str
    entity_id: str
    before_json: str | None
    after_json: str | None
    request_id: str | None
    created_at: datetime


class AuthLogOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    user_id: str | None
    username: str
    event_type: str
    ip_address: str | None
    user_agent: str | None
    reason: str | None
    created_at: datetime
