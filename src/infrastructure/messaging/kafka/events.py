from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr

NotificationSource = Literal["auth", "match", "security"]


class NotificationEvent(BaseModel):
    source: NotificationSource
    profile_id: UUID
    text: str
    email: EmailStr | None = None
    subject: str = "PythoNyashka"
    in_app: bool = True
    expires_at: datetime | None = None
