import logging

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.auth import dependencies
from src.auth.domain.schemas import (
    AuthTokens,
    ChangePasswordRequest,
    LoginRequest,
    PasswordForgotRequest,
    PasswordResetConfirmRequest,
    RefreshTokenRequest,
    RegisterRequest,
)
from src.auth.usecase import (
    ChangePassword,
    ConfirmPasswordReset,
    InvalidCredentialsError,
    InvalidOldPasswordError,
    InvalidRefreshTokenError,
    InvalidResetCodeError,
    InvalidSessionError,
    Login,
    Logout,
    PasswordResetUnavailableError,
    Refresh,
    Register,
    RequestPasswordReset,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Auth"])

bearer = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
)


@router.post("/login", response_model=None)
async def login(
    req: LoginRequest,
    usecase: Login = Depends(dependencies.login_uc),
) -> AuthTokens | JSONResponse:
    try:
        return await usecase.execute(req)
    except InvalidCredentialsError:
        return JSONResponse(
            status_code=401,
            content={"error": "Неверные данные для входа"},
        )

@router.post("/logout")
async def logout(
    req: RefreshTokenRequest,
    usecase: Logout = Depends(dependencies.logout_uc),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Response:
    try:
        if credentials is None:
            raise InvalidSessionError()

        await usecase.execute(
            req=req,
            access_token=credentials.credentials,
        )
    except InvalidSessionError:
        return JSONResponse(
            status_code=401,
            content={"error": "Невалидный токен или сессия"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    return Response(status_code=204)

@router.post("/register")
async def register(
    usecase: Register = Depends(dependencies.register_uc),
    req: RegisterRequest = Body(media_type="application/json")
) -> JSONResponse:
    id_ = await usecase.execute(req)
    return JSONResponse(status_code=201, content={"user_id": id_})

@router.post("/refresh", response_model=None)
async def refresh_token(
    req: RefreshTokenRequest,
    usecase: Refresh = Depends(dependencies.refresh_uc),
) -> AuthTokens | JSONResponse:
    try:
        return await usecase.execute(req)
    except InvalidRefreshTokenError:
        return JSONResponse(
            status_code=401,
            content={"error": "Невалидный или истёкший refresh-токен"},
        )

@router.post("/password/reset")
async def change_password(
    req: ChangePasswordRequest,
    usecase: ChangePassword = Depends(
        dependencies.change_password_uc,
    ),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Response:
    try:
        if credentials is None:
            raise InvalidCredentialsError()

        await usecase.execute(
            req=req,
            access_token=credentials.credentials,
        )
    except InvalidCredentialsError:
        return JSONResponse(
            status_code=401,
            content={"error": "Невалидный access-токен"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    except InvalidOldPasswordError:
        return JSONResponse(
            status_code=400,
            content={"error": "Неверный текущий пароль"},
        )

    return Response(status_code=204)


@router.post(
    "/password/forgot",
    status_code=204,
    responses={503: {"description": "Password reset delivery is unavailable"}},
)
async def forgot_password(
    req: PasswordForgotRequest,
    usecase: RequestPasswordReset = Depends(dependencies.request_password_reset_uc),
) -> Response:
    try:
        await usecase.execute(req)
    except PasswordResetUnavailableError:
        return JSONResponse(
            status_code=503,
            content={"error": "Не удалось отправить код. Попробуйте позже."},
        )
    return Response(status_code=204)


@router.post("/password/reset/confirm", status_code=204)
async def confirm_password_reset(
    req: PasswordResetConfirmRequest,
    usecase: ConfirmPasswordReset = Depends(dependencies.confirm_password_reset_uc),
) -> Response:
    try:
        await usecase.execute(req)
    except InvalidResetCodeError:
        return JSONResponse(
            status_code=400,
            content={"error": "Неверный, истёкший или уже использованный код"},
        )
    return Response(status_code=204)
