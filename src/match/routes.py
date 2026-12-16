from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response

from src.match import dependencies
from src.match.domain.schemas import MatchesGetResponse, MatchGet
from src.match.usecase import (
    AcceptMatch,
    GetMatchHistory,
    GetNextMatch,
    MatchNotFoundError,
    RejectMatch,
)

router = APIRouter(prefix="/matches", tags=["Matches"])


@router.get("", response_model=MatchGet)
async def get_match(
    profile_id: str = Query(..., description="Acting profile ID set by the BFF"),
    age_min: int | None = Query(None, ge=18),
    age_max: int | None = Query(None),
    tags: Annotated[list[str] | None, Query()] = None,
    gender: Literal["male", "female"] | None = Query(None),
    usecase: GetNextMatch = Depends(dependencies.get_next_match_uc),
) -> MatchGet | JSONResponse:
    try:
        return await usecase.execute(
            profile_id,
            age_min=age_min,
            age_max=age_max,
            tags=tags,
            gender=gender,
        )
    except MatchNotFoundError:
        return JSONResponse(status_code=404, content={"error": "No matches available"})


@router.get("/history", status_code=200)
async def get_match_history(
    profile_id: str = Query(..., description="Acting profile ID set by the BFF"),
    offset: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    usecase: GetMatchHistory = Depends(dependencies.get_match_history_uc),
) -> MatchesGetResponse:
    matches = await usecase.execute(profile_id, offset, limit)
    return MatchesGetResponse(matches=matches)


@router.post("/{match_id}/like", status_code=204)
async def accept_match(
    match_id: str,
    profile_id: str = Query(..., description="Acting profile ID set by the BFF"),
    usecase: AcceptMatch = Depends(dependencies.accept_match_uc),
) -> Response:
    try:
        await usecase.execute(match_id, profile_id)
    except MatchNotFoundError:
        return JSONResponse(status_code=404, content={"error": "Match not found"})
    return Response(status_code=204)


@router.post("/{match_id}/dislike", status_code=204)
async def reject_match(
    match_id: str,
    profile_id: str = Query(..., description="Acting profile ID set by the BFF"),
    usecase: RejectMatch = Depends(dependencies.reject_match_uc),
) -> Response:
    try:
        await usecase.execute(match_id, profile_id)
    except MatchNotFoundError:
        return JSONResponse(status_code=404, content={"error": "Match not found"})
    return Response(status_code=204)
