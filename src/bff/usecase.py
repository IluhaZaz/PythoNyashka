from asyncio import CancelledError
from collections.abc import Callable
from http import HTTPStatus
from typing import NoReturn
from uuid import UUID

import httpx
from fastapi import UploadFile

from generated.clients.auth.api.auth import (
    forgot_password,
    login,
    logout,
    refresh_token,
    register,
    reset_password,
    reset_password_confirm,
)
from generated.clients.auth.client import AuthenticatedClient, Client
from generated.clients.auth.models.auth_tokens import AuthTokens as ClientAuthTokens
from generated.clients.auth.models.login_request import LoginRequest as ClientLoginRequest
from generated.clients.auth.models.login_response_401 import LoginResponse401
from generated.clients.auth.models.logout_response_401 import LogoutResponse401
from generated.clients.auth.models.password_forgot_request import (
    PasswordForgotRequest as ClientPasswordForgotRequest,
)
from generated.clients.auth.models.password_reset_confirm_request import (
    PasswordResetConfirmRequest as ClientPasswordResetConfirmRequest,
)
from generated.clients.auth.models.password_reset_request import PasswordResetRequest
from generated.clients.auth.models.refresh_token_request import (
    RefreshTokenRequest as ClientRefreshTokenRequest,
)
from generated.clients.auth.models.refresh_token_response_401 import RefreshTokenResponse401
from generated.clients.auth.models.register_request import RegisterRequest
from generated.clients.auth.models.register_response_201 import RegisterResponse201
from generated.clients.auth.models.register_response_400 import RegisterResponse400
from generated.clients.auth.models.reset_password_response_400 import ResetPasswordResponse400
from generated.clients.auth.models.reset_password_response_401 import ResetPasswordResponse401
from generated.clients.chat.api.chats import (
    create_chat,
    get_attachment_access,
    get_chat_messages,
    get_chats,
    send_message,
)
from generated.clients.chat.client import Client as ChatClient
from generated.clients.chat.models.attachment_access import AttachmentAccess
from generated.clients.chat.models.attachment_access_response import AttachmentAccessResponse
from generated.clients.chat.models.chat_create import ChatCreate as ClientChatCreate
from generated.clients.chat.models.create_chat_response_200 import CreateChatResponse200
from generated.clients.chat.models.get_chat_messages_response_200 import GetChatMessagesResponse200
from generated.clients.chat.models.get_chats_response_200 import GetChatsResponse200
from generated.clients.chat.models.message_create import MessageCreate as ClientMessageCreate
from generated.clients.chat.types import UNSET, Unset
from generated.clients.match.api.matches import (
    accept_match,
    get_match,
    get_match_history,
    reject_match,
)
from generated.clients.match.client import Client as MatchClient
from generated.clients.media.api.media import get_media_by_id, upload_media
from generated.clients.media.client import Client as MediaClient
from generated.clients.media.models.error import Error as MediaClientError
from generated.clients.media.models.media_create import MediaCreate
from generated.clients.media.models.upload_media_response_201 import UploadMediaResponse201
from generated.clients.media.types import File
from generated.clients.notification.api.notifications import get_notifications, read_notification
from generated.clients.notification.client import Client as NotificationClient
from generated.clients.notification.models.error import Error as NotificationClientError
from generated.clients.notification.models.get_notifications_response_200 import (
    GetNotificationsResponse200,
)
from generated.clients.profile.api.profiles import (
    create_profile,
    delete_profile,
    get_avatar_usage,
    get_profile_by_id,
    update_profile,
)
from generated.clients.profile.client import Client as ProfileClient
from generated.clients.profile.models.create_profile_response_201 import CreateProfileResponse201
from generated.clients.profile.models.create_profile_response_409 import CreateProfileResponse409
from generated.clients.profile.models.get_profile_by_id_response_200 import (
    GetProfileByIdResponse200,
)
from generated.clients.profile.models.profile_create import ProfileCreate as ClientProfileCreate
from generated.clients.profile.models.profile_create_gender import ProfileCreateGender
from generated.clients.profile.models.profile_update import ProfileUpdate as ClientProfileUpdate
from src.bff.domain.schemas import (
    AuthTokens,
    ChangePasswordRequest,
    ChatCreate,
    ChatCreatedResponse,
    ChatListItem,
    ChatMessagesResponse,
    ChatsResponse,
    ErrorResponse,
    LoginRequest,
    MatchesGetResponse,
    MatchGet,
    MatchSwipe,
    MessageCreate,
    MessageGet,
    NotificationsGetResponse,
    PasswordForgotRequest,
    PasswordResetConfirmRequest,
    ProfileCreate,
    ProfileCreatedResponse,
    ProfileGetResponse,
    ProfileUpdate,
    PublicProfileGetResponse,
    RefreshTokenRequest,
)


class InvalidCredentialsError(Exception):
    def __init__(self, error: str) -> None:
        self.error = error
        super().__init__(error)


class GetNotifications:
    def __init__(self, profile_id: UUID | None, client: NotificationClient) -> None:
        self.profile_id = profile_id
        self.client = client

    async def execute(self, limit: int = 10, offset: int = 0) -> NotificationsGetResponse:
        if self.profile_id is None:
            raise InvalidCredentialsError("Невалидный access-токен")

        response = await get_notifications.asyncio_detailed(
            self.profile_id, client=self.client, limit=limit, offset=offset,
        )
        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, GetNotificationsResponse200,
        ):
            return NotificationsGetResponse.model_validate_json(response.content)
        raise RuntimeError(f"Unexpected Notification Service response: {response.status_code}")


class NotificationNotFoundError(Exception):
    def __init__(self, error: str) -> None:
        self.error = error
        super().__init__(error)


class ReadNotification:
    def __init__(self, profile_id: UUID | None, client: NotificationClient) -> None:
        self.profile_id = profile_id
        self.client = client

    async def execute(self, notification_id: UUID) -> None:
        if self.profile_id is None:
            raise InvalidCredentialsError("Невалидный access-токен")

        response = await read_notification.asyncio_detailed(
            notification_id, client=self.client, profile_id=self.profile_id,
        )
        if response.status_code == HTTPStatus.NO_CONTENT:
            return
        if response.status_code == HTTPStatus.NOT_FOUND and isinstance(
            response.parsed, NotificationClientError,
        ):
            error = ErrorResponse.model_validate_json(response.content)
            raise NotificationNotFoundError(error.error)

        raise RuntimeError(f"Unexpected Notification Service response: {response.status_code}")


class Login:
    def __init__(self, client: Client) -> None:
        self.client = client

    async def execute(self, req: LoginRequest) -> AuthTokens:
        response = await login.asyncio_detailed(
            client=self.client,
            body=ClientLoginRequest(email=str(req.email), password=req.password),
        )

        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, ClientAuthTokens,
        ):
            return AuthTokens.model_validate(response.parsed.to_dict())

        if response.status_code == HTTPStatus.UNAUTHORIZED and isinstance(
            response.parsed, LoginResponse401,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise InvalidCredentialsError(error.error)

        raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")


class Refresh:
    def __init__(self, client: Client) -> None:
        self.client = client

    async def execute(self, req: RefreshTokenRequest) -> AuthTokens:
        response = await refresh_token.asyncio_detailed(
            client=self.client,
            body=ClientRefreshTokenRequest(refresh_token=req.refresh_token),
        )
        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, ClientAuthTokens,
        ):
            return AuthTokens.model_validate(response.parsed.to_dict())
        if response.status_code == HTTPStatus.UNAUTHORIZED and isinstance(
            response.parsed, RefreshTokenResponse401,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise InvalidCredentialsError(error.error)

        raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")


class Logout:
    def __init__(self, client: AuthenticatedClient | None) -> None:
        self.client = client

    async def execute(self, req: RefreshTokenRequest) -> None:
        if self.client is None:
            raise InvalidCredentialsError("Невалидный токен или сессия")

        response = await logout.asyncio_detailed(
            client=self.client,
            body=ClientRefreshTokenRequest(refresh_token=req.refresh_token),
        )
        if response.status_code == HTTPStatus.NO_CONTENT:
            return
        if response.status_code == HTTPStatus.UNAUTHORIZED and isinstance(
            response.parsed, LogoutResponse401,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise InvalidCredentialsError(error.error)

        raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")


class InvalidOldPasswordError(Exception):
    def __init__(self, error: str) -> None:
        self.error = error
        super().__init__(error)


class ChangePassword:
    def __init__(self, client: AuthenticatedClient | None) -> None:
        self.client = client

    async def execute(self, req: ChangePasswordRequest) -> None:
        if self.client is None:
            raise InvalidCredentialsError("Невалидный access-токен")

        response = await reset_password.asyncio_detailed(
            client=self.client,
            body=PasswordResetRequest(
                old_password=req.old_password,
                new_password=req.new_password,
            ),
        )
        if response.status_code == HTTPStatus.NO_CONTENT:
            return
        if response.status_code == HTTPStatus.BAD_REQUEST and isinstance(
            response.parsed, ResetPasswordResponse400,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise InvalidOldPasswordError(error.error)
        if response.status_code == HTTPStatus.UNAUTHORIZED and isinstance(
            response.parsed, ResetPasswordResponse401,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise InvalidCredentialsError(error.error)

        raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")


class InvalidResetCodeError(Exception):
    def __init__(self, error: str) -> None:
        self.error = error
        super().__init__(error)


class ForgotPassword:
    def __init__(self, client: Client) -> None:
        self.client = client

    async def execute(self, req: PasswordForgotRequest) -> None:
        try:
            response = await forgot_password.asyncio_detailed(
                client=self.client,
                body=ClientPasswordForgotRequest(email=str(req.email)),
            )
        except httpx.RequestError as exc:
            raise APIRequestError(
                HTTPStatus.SERVICE_UNAVAILABLE, "Не удалось отправить код. Попробуйте позже.",
            ) from exc
        if response.status_code == HTTPStatus.SERVICE_UNAVAILABLE:
            raise APIRequestError(
                HTTPStatus.SERVICE_UNAVAILABLE, "Не удалось отправить код. Попробуйте позже.",
            )
        if response.status_code != HTTPStatus.NO_CONTENT:
            raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")


class ResetPassword:
    def __init__(self, client: Client) -> None:
        self.client = client

    async def execute(self, req: PasswordResetConfirmRequest) -> None:
        response = await reset_password_confirm.asyncio_detailed(
            client=self.client,
            body=ClientPasswordResetConfirmRequest(
                email=str(req.email),
                code=req.code,
                new_password=req.new_password,
            ),
        )
        if response.status_code == HTTPStatus.NO_CONTENT:
            return
        if response.status_code == HTTPStatus.BAD_REQUEST:
            error = ErrorResponse.model_validate_json(response.content)
            raise InvalidResetCodeError(error.error)
        raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")


class ProfileAlreadyExistsError(Exception):
    def __init__(self, error: str) -> None:
        self.error = error
        super().__init__(error)


class CreateProfile:
    def __init__(
        self,
        auth_client: Client,
        profile_client: ProfileClient,
        media_client: MediaClient,
    ) -> None:
        self.auth_client = auth_client
        self.profile_client = profile_client
        self.media_client = media_client

    async def execute(self, req: ProfileCreate) -> ProfileCreatedResponse:
        body = ClientProfileCreate(
            email=str(req.email),
            name=req.name,
            surname=req.surname,
            age=req.age,
            bio=req.bio,
            gender=ProfileCreateGender(req.gender),
            tags=list(req.tags),
        )
        if req.avatar is not None:
            body.avatar_id = str(await self._upload_avatar(req.avatar))

        response = await create_profile.asyncio_detailed(client=self.profile_client, body=body)
        if response.status_code == HTTPStatus.CONFLICT and isinstance(
            response.parsed, CreateProfileResponse409,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise ProfileAlreadyExistsError(error.error)

        if response.status_code != HTTPStatus.CREATED or not isinstance(
            response.parsed, CreateProfileResponse201,
        ):
            raise RuntimeError(f"Unexpected Profile Service response: {response.status_code}")

        profile = ProfileCreatedResponse(id=UUID(response.parsed.id))
        try:
            await self._register_user(req, profile.id)
        except (Exception, CancelledError):
            await self._delete_profile(profile.id)
            raise

        return profile

    async def _upload_avatar(self, avatar: UploadFile) -> UUID:
        return await _upload_media(avatar, self.media_client)

    async def _register_user(self, req: ProfileCreate, profile_id: UUID) -> None:
        response = await register.asyncio_detailed(
            client=self.auth_client,
            body=RegisterRequest(
                email=str(req.email),
                password=req.password,
                profile_id=profile_id,
            ),
        )
        if response.status_code == HTTPStatus.BAD_REQUEST and isinstance(
            response.parsed, RegisterResponse400,
        ):
            error = ErrorResponse.model_validate(response.parsed.to_dict())
            raise ProfileAlreadyExistsError(error.error)
        if response.status_code != HTTPStatus.CREATED or not isinstance(
            response.parsed, RegisterResponse201,
        ):
            raise RuntimeError(f"Unexpected Auth Service response: {response.status_code}")

    async def _delete_profile(self, profile_id: UUID) -> None:
        response = await delete_profile.asyncio_detailed(
            str(profile_id), client=self.profile_client,
        )
        if response.status_code != HTTPStatus.NO_CONTENT:
            raise RuntimeError(f"Profile rollback failed: {response.status_code}")


class MediaNotFoundError(Exception):
    pass


class GetMedia:
    def __init__(
        self, profile_id: UUID | None, media_client: MediaClient,
        chat_client: ChatClient, profile_client: ProfileClient,
    ) -> None:
        self.profile_id = profile_id
        self.media_client = media_client
        self.chat_client = chat_client
        self.profile_client = profile_client

    async def execute(self, media_id: UUID) -> tuple[bytes, str, str | None]:
        if self.profile_id is None:
            raise InvalidCredentialsError("Невалидный access-токен")

        try:
            await self._require_access(media_id, self.profile_id)
            response = await get_media_by_id.asyncio_detailed(media_id, client=self.media_client)
        except (httpx.RequestError, KeyError, TypeError, ValueError) as exc:
            raise APIRequestError(HTTPStatus.BAD_GATEWAY, "Media request failed") from exc
        if response.status_code == HTTPStatus.OK and isinstance(response.parsed, File):
            return (
                response.content,
                response.headers.get("content-type", "application/octet-stream"),
                response.headers.get("content-disposition"),
            )
        if response.status_code == HTTPStatus.NOT_FOUND:
            raise MediaNotFoundError()

        raise APIRequestError(HTTPStatus.BAD_GATEWAY, "Unexpected Media Service response")

    async def _require_access(self, media_id: UUID, profile_id: UUID) -> None:
        result = await get_attachment_access.asyncio_detailed(
            media_id, client=self.chat_client, profile_id=profile_id,
        )
        if result.status_code != HTTPStatus.OK or not isinstance(
            result.parsed, AttachmentAccessResponse,
        ):
            raise APIRequestError(HTTPStatus.BAD_GATEWAY, "Attachment access check failed")

        if result.parsed.access == AttachmentAccess.ALLOWED:
            return
        if result.parsed.access == AttachmentAccess.DENIED:
            raise MediaNotFoundError()

        avatar = await get_avatar_usage.asyncio_detailed(media_id, client=self.profile_client)
        if avatar.status_code == HTTPStatus.NO_CONTENT:
            return
        if avatar.status_code == HTTPStatus.NOT_FOUND:
            raise MediaNotFoundError()
        raise APIRequestError(HTTPStatus.BAD_GATEWAY, "Avatar access check failed")


class ProfileNotFoundError(Exception):
    def __init__(self, error: str) -> None:
        self.error = error
        super().__init__(error)


class GetProfile:
    def __init__(self, profile_id: UUID | None, profile_client: ProfileClient) -> None:
        self.profile_id = profile_id
        self.profile_client = profile_client

    async def execute(self) -> ProfileGetResponse:
        if self.profile_id is None:
            raise InvalidCredentialsError("Невалидный access-токен")

        return ProfileGetResponse.model_validate_json(await self._fetch(self.profile_id))

    async def get_public(self, profile_id: UUID) -> PublicProfileGetResponse:
        _require_profile_id(self.profile_id)
        try:
            content = await self._fetch(profile_id)
        except ProfileNotFoundError as exc:
            raise APIRequestError(HTTPStatus.NOT_FOUND, exc.error) from exc
        return PublicProfileGetResponse.model_validate_json(content)

    async def _fetch(self, profile_id: UUID) -> bytes:
        response = await get_profile_by_id.asyncio_detailed(
            str(profile_id), client=self.profile_client,
        )
        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, GetProfileByIdResponse200,
        ):
            return response.content
        if response.status_code == HTTPStatus.NOT_FOUND:
            error = ErrorResponse.model_validate_json(response.content)
            raise ProfileNotFoundError(error.error)

        raise RuntimeError(f"Unexpected Profile Service response: {response.status_code}")


class UpdateProfile:
    def __init__(
        self,
        profile_id: UUID | None,
        profile_client: ProfileClient,
        media_client: MediaClient,
    ) -> None:
        self.profile_id = profile_id
        self.profile_client = profile_client
        self.media_client = media_client

    async def execute(self, req: ProfileUpdate) -> None:
        if self.profile_id is None:
            raise InvalidCredentialsError("Невалидный access-токен")

        profile_id = str(self.profile_id)
        profile = await get_profile_by_id.asyncio_detailed(profile_id, client=self.profile_client)
        if profile.status_code == HTTPStatus.NOT_FOUND:
            error = ErrorResponse.model_validate_json(profile.content)
            raise ProfileNotFoundError(error.error)
        if profile.status_code != HTTPStatus.OK:
            raise RuntimeError(f"Unexpected Profile Service response: {profile.status_code}")

        body = ClientProfileUpdate.from_dict(
            req.model_dump(exclude_none=True, exclude={"avatar"}),
        )
        if req.avatar is not None:
            body.avatar_id = str(await _upload_media(req.avatar, self.media_client))
        if not body.to_dict():
            return

        response = await update_profile.asyncio_detailed(
            profile_id=profile_id,
            client=self.profile_client,
            body=body,
        )
        if response.status_code == HTTPStatus.NO_CONTENT:
            return
        if response.status_code == HTTPStatus.NOT_FOUND:
            error = ErrorResponse.model_validate_json(response.content)
            raise ProfileNotFoundError(error.error)

        raise RuntimeError(f"Unexpected Profile Service response: {response.status_code}")


class MediaUploadError(RuntimeError):
    def __init__(self, status_code: HTTPStatus, error: str) -> None:
        self.status_code = status_code
        self.error = error
        super().__init__(error)


async def _upload_media(file: UploadFile, client: MediaClient) -> UUID:
    response = await upload_media.asyncio_detailed(
        client=client,
        body=MediaCreate(file=File(
            payload=file.file,
            file_name=file.filename,
            mime_type=file.content_type or "application/octet-stream",
        )),
    )
    if isinstance(response.parsed, MediaClientError):
        raise MediaUploadError(response.status_code, response.parsed.error)
    if response.status_code != HTTPStatus.CREATED or not isinstance(
        response.parsed, UploadMediaResponse201,
    ):
        raise RuntimeError(f"Unexpected Media Service response: {response.status_code}")
    return response.parsed.id


class APIRequestError(Exception):
    def __init__(self, status_code: HTTPStatus, error: str) -> None:
        self.status_code = status_code
        self.error = error
        super().__init__(error)


def _require_profile_id(profile_id: UUID | None) -> UUID:
    if profile_id is None:
        raise APIRequestError(HTTPStatus.UNAUTHORIZED, "Невалидный access-токен")
    return profile_id


class Chats:
    def __init__(
        self, profile_id: UUID | None, client: ChatClient, media_client: MediaClient,
    ) -> None:
        self.profile_id = profile_id
        self.client = client
        self.media_client = media_client

    async def create(self, req: ChatCreate) -> ChatCreatedResponse:
        profile_id = _require_profile_id(self.profile_id)
        contact_ids = list(dict.fromkeys([profile_id, *req.contact_ids]))
        response = await create_chat.asyncio_detailed(
            client=self.client, body=ClientChatCreate(contact_ids=contact_ids),
        )
        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, CreateChatResponse200,
        ):
            return ChatCreatedResponse(id=response.parsed.id)
        self._raise_response_error(response.status_code, response.content)

    async def list(self) -> ChatsResponse:
        profile_id = _require_profile_id(self.profile_id)
        response = await get_chats.asyncio_detailed(client=self.client, profile_id=profile_id)
        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, GetChatsResponse200,
        ):
            chat_ids = response.parsed.chat_ids
            memberships = response.parsed.chats
            chats: list[ChatListItem] = []
            if not isinstance(memberships, Unset):
                for chat in memberships:
                    others = [member for member in chat.participant_ids if member != profile_id]
                    contact_id = (
                        others[0] if len(chat.participant_ids) == 2 and len(others) == 1 else None
                    )
                    chats.append(ChatListItem(id=chat.id, contact_id=contact_id))
            return ChatsResponse(
                chat_ids=[] if isinstance(chat_ids, Unset) else chat_ids,
                chats=chats,
            )
        self._raise_response_error(response.status_code, response.content)

    async def _require_member(self, chat_id: UUID) -> None:
        if chat_id not in (await self.list()).chat_ids:
            raise APIRequestError(HTTPStatus.NOT_FOUND, "Chat not found")

    async def send(self, chat_id: UUID, req: MessageCreate) -> None:
        sender_id = _require_profile_id(self.profile_id)
        await self._require_member(chat_id)

        media_ids: list[UUID] = []
        for file in req.media:
            try:
                media_ids.append(await _upload_media(file, self.media_client))
            except MediaUploadError as exc:
                raise APIRequestError(exc.status_code, exc.error) from exc

        response = await send_message.asyncio_detailed(
            chat_id,
            client=self.client,
            body=ClientMessageCreate(sender_id=sender_id, text=req.text, media=media_ids),
        )
        if response.status_code != HTTPStatus.NO_CONTENT:
            self._raise_response_error(response.status_code, response.content)

    async def messages(
        self,
        chat_id: UUID,
        offset: int,
        limit: int | None,
        media_url: Callable[[UUID], str],
    ) -> ChatMessagesResponse:
        await self._require_member(chat_id)
        response = await get_chat_messages.asyncio_detailed(
            chat_id, client=self.client, offset=offset, limit=UNSET if limit is None else limit,
        )
        if response.status_code == HTTPStatus.OK and isinstance(
            response.parsed, GetChatMessagesResponse200,
        ):
            messages = response.parsed.messages
            return ChatMessagesResponse(
                chat_id=response.parsed.chat_id,
                messages=[] if isinstance(messages, Unset) else [
                    MessageGet(
                        id=message.id,
                        sender_id=message.sender_id,
                        text=message.text,
                        media=[media_url(media_id) for media_id in message.media],
                        sent_at=None if isinstance(message.sent_at, Unset) else message.sent_at,
                    )
                    for message in messages
                ],
            )
        self._raise_response_error(response.status_code, response.content)

    @staticmethod
    def _raise_response_error(status_code: HTTPStatus, content: bytes) -> NoReturn:
        if status_code == HTTPStatus.NOT_FOUND:
            error = ErrorResponse.model_validate_json(content)
            raise APIRequestError(status_code, error.error)
        raise RuntimeError(f"Unexpected Chat Service response: {status_code}")


class Matches:
    def __init__(self, profile_id: UUID | None, client: MatchClient) -> None:
        self.profile_id = profile_id
        self.client = client

    async def get_next(
        self,
        *,
        age_min: int | None = None,
        age_max: int | None = None,
        tags: list[str] | None = None,
        gender: str | None = None,
    ) -> MatchGet:
        response = await get_match.asyncio_detailed(
            client=self.client,
            profile_id=_require_profile_id(self.profile_id),
            age_min=age_min,
            age_max=age_max,
            tags=tags,
            gender=gender,
        )
        if response.parsed is not None:
            return MatchGet.model_validate(response.parsed.to_dict())
        self._raise_response_error(response.status_code, response.content)

    async def history(self, offset: int, limit: int) -> MatchesGetResponse:
        response = await get_match_history.asyncio_detailed(
            client=self.client,
            profile_id=_require_profile_id(self.profile_id),
            offset=offset,
            limit=limit,
        )
        if response.parsed is not None:
            return MatchesGetResponse.model_validate(response.parsed.to_dict())
        self._raise_response_error(response.status_code, response.content)

    async def swipe(self, match_id: UUID, answer: MatchSwipe) -> None:
        operation = accept_match if answer == "like" else reject_match
        response = await operation.asyncio_detailed(
            match_id, client=self.client, profile_id=_require_profile_id(self.profile_id),
        )
        if response.status_code != HTTPStatus.NO_CONTENT:
            self._raise_response_error(response.status_code, response.content)

    @staticmethod
    def _raise_response_error(status_code: HTTPStatus, content: bytes) -> NoReturn:
        if status_code == HTTPStatus.NOT_FOUND:
            error = ErrorResponse.model_validate_json(content)
            raise APIRequestError(status_code, error.error)
        raise APIRequestError(HTTPStatus.BAD_GATEWAY, "Unexpected Match Service response")
