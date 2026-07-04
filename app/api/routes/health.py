"""Liveness and readiness endpoints.

Kept separate from business routes and unauthenticated since orchestrators
(Docker, k8s, load balancers) poll these frequently and expect a fast,
dependency-free liveness check plus a dependency-aware readiness check.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.session import get_db

logger = logging.getLogger("app.health")

router = APIRouter(tags=["health"])


@router.get("/health", status_code=status.HTTP_200_OK)
def health() -> dict[str, str]:
    """Liveness probe: process is up and able to handle requests. Never
    touches the database, so it can't report unhealthy just because a
    downstream dependency is slow or down.
    """
    return {"status": "ok"}


@router.get("/ready", status_code=status.HTTP_200_OK)
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    """Readiness probe: process is up AND its database dependency is
    reachable. A load balancer should stop routing traffic here if this
    fails, even though the process itself is still alive.
    """
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("readiness_check_failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from None
    return {"status": "ready"}
