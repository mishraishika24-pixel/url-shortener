"""The redirect endpoint — the hot path of the whole service.

Registered last in main.py (see create_app) because `/{code}` is a
catch-all path; every other router (health, urls) must get a chance to
match first or this route would shadow them.
"""

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from starlette import status

from app.api.deps import get_url_service
from app.services.url_service import UrlService

router = APIRouter(tags=["redirect"])


@router.get("/{code}")
def redirect_to_original_url(
    code: str, service: UrlService = Depends(get_url_service)
) -> RedirectResponse:
    short_url = service.resolve(code)
    # 302 (not 301): a 301 would let browsers cache the redirect
    # permanently, so repeat visits would never hit the server again and
    # access_count would stop reflecting real traffic. Documented trade-off.
    return RedirectResponse(
        url=short_url.original_url, status_code=status.HTTP_302_FOUND
    )
