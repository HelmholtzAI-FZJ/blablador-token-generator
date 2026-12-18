"""What the API gateway fetches to apply the service's policy.

Authenticated by model_access.gateway_token, a secret shared with the
gateway; the endpoint does not exist while it is empty."""
from secrets import compare_digest

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.validate import extract_bearer_token
from app.config import get_config
from app.database import get_db
from app.model_access import gateway_policy

router = APIRouter(prefix="/api/v1/gateway", tags=["gateway"])


def require_gateway(bearer_token: str | None = Depends(extract_bearer_token)) -> None:
    expected = get_config().model_access.gateway_token.strip()
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    if not bearer_token or not compare_digest(bearer_token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid gateway token", headers={"WWW-Authenticate": "Bearer"})


@router.get("/model-access", dependencies=[Depends(require_gateway)])
async def model_access(request: Request, db: AsyncSession = Depends(get_db)):
    """The restricting roles with their model patterns, and who holds them
    by email domain and by email. See app.model_access."""
    return JSONResponse(await gateway_policy(db), headers={"Cache-Control": "no-store"})
