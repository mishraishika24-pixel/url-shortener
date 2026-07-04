"""Liveness endpoint.

Kept separate from business routes and unauthenticated since orchestrators
(Docker, k8s, load balancers) poll this frequently and expect a fast,
dependency-free liveness check. The readiness endpoint (which does check
the database) is added alongside the database session wiring.
"""

from fastapi import APIRouter, status

router = APIRouter(tags=["health"])


@router.get("/health", status_code=status.HTTP_200_OK)
def health() -> dict[str, str]:
    """Liveness probe: process is up and able to handle requests. Never
    touches the database, so it can't report unhealthy just because a
    downstream dependency is slow or down.
    """
    return {"status": "ok"}
