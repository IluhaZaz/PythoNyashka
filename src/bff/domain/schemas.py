from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import UploadFile
from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field, WithJsonSchema

from src.bff.domain.tags import ProfileTag


class LoginRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    email: EmailStr
    password: str


class AuthTokens(BaseModel):
    model_config = ConfigDict(strict=True)

    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"]
    expires_in: int | None = None


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    old_password: str = Field(repr=False, json_schema_extra={"writeOnly": True})
    new_password: str = Field(repr=False, json_schema_extra={"writeOnly": True})


class PasswordForgotRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    email: EmailStr


class PasswordResetConfirmRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    email: EmailStr
    code: str
    new_password: str = Field(repr=False, json_schema_extra={"writeOnly": True})


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    refresh_token: str = Field(repr=False, json_schema_extra={"writeOnly": True})


class ErrorResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    error: str


MatchSwipe = Literal["like", "dislike"]


class MatchGet(BaseModel):
    id: UUID
    initiator_profile_id: UUID = Field(alias="initiatorProfileId")
    target_profile_id: UUID = Field(alias="targetProfileId")
    status: Literal["noResponse", "accepted", "rejected"]
    created_at: datetime = Field(alias="createdAt")


class MatchHistoryItem(MatchGet):
    my_swipe: MatchSwipe | None = Field(
        alias="mySwipe",
        description="The viewer's own swipe, or null if they have not swiped.",
    )


class MatchesGetResponse(BaseModel):
    matches: list[MatchHistoryItem]


class NotificationGet(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    profile_id: UUID
    text: str
    is_read: bool
    is_sent: bool
    created_at: datetime


class NotificationsGetResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    notifications: list[NotificationGet]


class ProfileCreate(BaseModel):
    model_config = ConfigDict(strict=True)

    email: EmailStr
    password: str = Field(repr=False, json_schema_extra={"writeOnly": True})
    name: str = Field(min_length=1, max_length=100)
    surname: str = Field(min_length=1, max_length=100)
    age: int = Field(strict=False, gt=0, lt=150)
    bio: str = Field(max_length=1000)
    gender: Literal["male", "female"]
    tags: list[ProfileTag]
    avatar: UploadFile | None = None


class ProfileCreatedResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID


class PublicProfileGet(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    name: str
    surname: str
    age: int
    bio: str
    gender: Literal["male", "female"]
    tags: list[str]
    avatar: UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("avatar", "avatar_id"),
    )


class PublicProfileGetResponse(BaseModel):
    profile: PublicProfileGet


class ProfileGet(PublicProfileGet):
    created_at: datetime
    updated_at: datetime
    email: EmailStr | None = None


class ProfileGetResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    profile: ProfileGet


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str | None = Field(default=None, min_length=1, max_length=100)
    surname: str | None = Field(default=None, min_length=1, max_length=100)
    age: int | None = Field(default=None, strict=False, gt=0, lt=150)
    bio: str | None = Field(default=None, max_length=1000)
    gender: Literal["male", "female"] | None = None
    tags: list[ProfileTag] | None = None
    avatar: UploadFile | None = None


class ChatCreate(BaseModel):
    contact_ids: list[UUID] = Field(alias="contactIds")


class ChatCreatedResponse(BaseModel):
    id: UUID


class ChatListItem(BaseModel):
    id: UUID
    contact_id: UUID | None = Field(serialization_alias="contactId")


class ChatsResponse(BaseModel):
    chat_ids: list[UUID] = Field(serialization_alias="chatIds")
    chats: list[ChatListItem]


class MessageCreate(BaseModel):
    text: str
    # Swagger UI uses format: binary to render a file picker for each array item.
    media: list[Annotated[
        UploadFile,
        WithJsonSchema({"type": "string", "format": "binary"}, mode="validation"),
    ]] = Field(
        default_factory=list,
        description="Optional attachments. Add one file per item.",
    )


class MessageGet(BaseModel):
    id: UUID
    sender_id: UUID = Field(serialization_alias="senderId")
    text: str
    media: list[str]
    sent_at: datetime | None = Field(default=None, serialization_alias="sentAt")


class ChatMessagesResponse(BaseModel):
    chat_id: UUID = Field(serialization_alias="chatId")
    messages: list[MessageGet]
