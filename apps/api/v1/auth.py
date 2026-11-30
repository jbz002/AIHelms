from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.deps import get_current_user, get_db
from exceptions import NotFoundError, UnauthorizedError
from models.auth import OAuth2CodeRequest, OidcLoginRequest, TicketLoginRequest
from services import auth_service, oidc_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
async def get_me(
    session: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        user_info = await auth_service.get_current_user_info(
            session, current_user["id"]
        )
    except NotFoundError:
        raise HTTPException(status_code=404, detail="用户不存在")
    # is_admin 优先用 JWT 动态值：SSO 用户由 app_roles 映射（oauth2_login 签 JWT 时写入），
    # DB user.is_admin 是静态默认 False。不覆盖则 SSO admin 登不进 admin 守卫。
    user_info["is_admin"] = current_user["is_admin"]
    return {"code": 200, "message": "ok", "data": user_info}


@router.get("/providers")
async def list_login_providers():
    """公开端点：登录页据此渲染可用身份源（只含开关与显示名，无凭据）。"""
    return {"code": 200, "message": "ok", "data": auth_service.list_login_providers()}


_ALLOWED_REDIRECT_SUFFIX = "/auth/callback"


def _validate_redirect_uri(redirect_uri: str) -> None:
    """回调地址必须落在本站 /auth/callback（含 admin 的 /admin/auth/callback）且不带 query。

    IdP 侧还会按注册白名单再校验；这里只做本地防误用，不依赖 Host 头
    （反向代理下 Host 可能被改写）。
    """
    parsed = urlparse(redirect_uri)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or parsed.query
        or parsed.fragment
        or not parsed.path.rstrip("/").endswith(_ALLOWED_REDIRECT_SUFFIX)
    ):
        raise HTTPException(status_code=400, detail="redirect_uri 非法")


@router.get("/login/oidc/authorize")
async def oidc_authorize(redirect_uri: str):
    _validate_redirect_uri(redirect_uri)
    try:
        authorize_url = await oidc_service.build_authorize_url(redirect_uri)
    except UnauthorizedError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return {"code": 200, "message": "ok", "data": {"authorize_url": authorize_url}}


@router.post("/login/oidc", summary="OpenID Connect 登录")
async def oidc_login(req: OidcLoginRequest, session: AsyncSession = Depends(get_db)):
    try:
        token, _user = await oidc_service.login_with_code(session, req.code, req.state)
    except UnauthorizedError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return {
        "code": 200,
        "message": "登录成功",
        "data": {"access_token": token, "token_type": "bearer"},
    }


@router.post("/login/oauth2", summary="AI Hub OAuth2 登录")
async def oauth2_login(req: OAuth2CodeRequest, session: AsyncSession = Depends(get_db)):
    try:
        token, _user = await auth_service.oauth2_login(session, req.code)
    except UnauthorizedError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return {
        "code": 200,
        "message": "登录成功",
        "data": {"access_token": token, "token_type": "bearer"},
    }


@router.post("/login/ticket", summary="AI Hub Ticket 登录")
async def ticket_login(
    req: TicketLoginRequest, session: AsyncSession = Depends(get_db)
):
    try:
        token, _user = await auth_service.ticket_login(session, req.ticket)
    except UnauthorizedError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return {
        "code": 200,
        "message": "登录成功",
        "data": {"access_token": token, "token_type": "bearer"},
    }


@router.post("/logout", summary="退出登录")
async def logout():
    # 本地 JWT 无状态，登出由前端清 token；后端仅返回成功
    return {"code": 200, "message": "已退出登录", "data": {}}
