"""Kullanıcı hesabı ve senkron uç noktaları (/account/...).

İstemci giriş yapınca aldığı anahtarı "Authorization: Bearer <anahtar>"
başlığıyla gönderir. Ayrıntılar: server/accounts.py
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import accounts, deploy

router = APIRouter(prefix="/account", tags=["account"])

# IP başına deneme sınırları (şifre tahminini ve toplu hesap açmayı yavaşlatır).
_login_limiter = deploy.RateLimiter(per_ip=10, window=10 * 60, total=3000)
_register_limiter = deploy.RateLimiter(per_ip=5, window=60 * 60, total=300)
_sync_limiter = deploy.RateLimiter(per_ip=240, window=10 * 60)


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    device: str = Field(default="", max_length=120)


class RecoverBody(BaseModel):
    username: str = Field(max_length=64)
    recovery_code: str = Field(max_length=64)
    new_password: str = Field(max_length=256)
    device: str = Field(default="", max_length=120)


class PasswordBody(BaseModel):
    old_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class DeleteBody(BaseModel):
    password: str = Field(max_length=256)


class LogoutBody(BaseModel):
    everywhere: bool = False


class DataBody(BaseModel):
    data: dict
    base_version: int = Field(ge=0)


def _error(exc: accounts.AccountError) -> JSONResponse:
    return JSONResponse({"detail": exc.message, "code": exc.code}, status_code=exc.status)


def _too_many() -> JSONResponse:
    return JSONResponse(
        {"detail": "Çok fazla deneme yapıldı, birkaç dakika sonra tekrar dene. "
                   "/ Too many attempts, please try again in a few minutes.",
         "code": "rate_limited"},
        status_code=429,
    )


def _unauthorized() -> JSONResponse:
    return JSONResponse(
        {"detail": "Oturum geçersiz ya da süresi doldu, tekrar giriş yap.", "code": "no_session"},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _current_user(request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    return accounts.user_for_token(auth[7:].strip())


def _no_store(payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})


@router.get("/status")
def account_status():
    """Hesap sistemi açık mı, veriler kalıcı mı (giriş gerekmez)."""
    return {"enabled": True, "storage": accounts.backend_name(), "persistent": accounts.is_persistent()}


@router.post("/register")
def account_register(body: Credentials, request: Request):
    if not _register_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    try:
        return _no_store(accounts.register(body.username, body.password, body.device), 201)
    except accounts.AccountError as exc:
        return _error(exc)


@router.post("/login")
def account_login(body: Credentials, request: Request):
    if not _login_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    try:
        return _no_store(accounts.login(body.username, body.password, body.device))
    except accounts.AccountError as exc:
        return _error(exc)


@router.post("/recover")
def account_recover(body: RecoverBody, request: Request):
    if not _login_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    try:
        return _no_store(accounts.recover(body.username, body.recovery_code, body.new_password, body.device))
    except accounts.AccountError as exc:
        return _error(exc)


@router.get("/me")
def account_me(request: Request):
    user = _current_user(request)
    if not user:
        return _unauthorized()
    return _no_store(accounts.me(user))


@router.post("/logout")
def account_logout(request: Request, body: LogoutBody | None = None):
    user = _current_user(request)
    if not user:
        return _no_store({"ok": True})
    accounts.logout(user, everywhere=bool(body and body.everywhere))
    return _no_store({"ok": True})


@router.post("/password")
def account_password(body: PasswordBody, request: Request):
    if not _login_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    user = _current_user(request)
    if not user:
        return _unauthorized()
    try:
        accounts.change_password(user, body.old_password, body.new_password)
    except accounts.AccountError as exc:
        return _error(exc)
    return _no_store({"ok": True})


@router.post("/delete")
def account_delete(body: DeleteBody, request: Request):
    if not _login_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    user = _current_user(request)
    if not user:
        return _unauthorized()
    try:
        accounts.delete_account(user, body.password)
    except accounts.AccountError as exc:
        return _error(exc)
    return _no_store({"ok": True})


@router.get("/data")
def account_get_data(request: Request):
    if not _sync_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    user = _current_user(request)
    if not user:
        return _unauthorized()
    return _no_store(accounts.get_data(user))


@router.put("/data")
def account_put_data(body: DataBody, request: Request):
    if not _sync_limiter.allow(deploy.client_ip(request)):
        return _too_many()
    user = _current_user(request)
    if not user:
        return _unauthorized()
    try:
        return _no_store(accounts.put_data(user, body.data, body.base_version))
    except accounts.AccountError as exc:
        if exc.code == "conflict":
            current = accounts.get_data(user)
            return _no_store({"detail": exc.message, "code": "conflict", **current}, 409)
        return _error(exc)
