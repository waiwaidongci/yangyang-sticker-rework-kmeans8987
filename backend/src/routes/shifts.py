from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.security import current_user, require
from src.schemas.shifts import (
    ClaimInput, ClaimItem, ClaimResult, RecordInput, RecordResult, ShiftDetail, ShiftInput, ShiftItem,
)
from src.services import shifts


router = APIRouter(prefix="/shifts", tags=["Rework shifts"])


@router.post("", response_model=ShiftDetail, status_code=201)
def open_shift(
    data: ShiftInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.LEADER)),
):
    if not write_allowed(f"shift_open:{user['id']}", 10):
        raise Problem(429, "shift_limited", "Shift quota reached.")
    return shifts.open_shift(data, user["id"], key)


@router.get("", response_model=list[ShiftItem])
def list_shifts(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return shifts.list_shifts(limit, offset)


@router.get("/{shift_id}", response_model=ShiftDetail)
def shift_detail(
    shift_id: UUID,
    as_of_seq: Annotated[int | None, Query(ge=1)] = None,
    _user=Depends(current_user),
):
    return shifts.detail(shift_id, as_of_seq)


@router.post("/{shift_id}/records", response_model=RecordResult, status_code=201)
def enter_record(
    shift_id: UUID,
    data: RecordInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"shift_record:{user['id']}", 60):
        raise Problem(429, "record_limited", "Record quota reached.")
    return shifts.enter_record(shift_id, data, user["id"], key)


@router.post("/{shift_id}/claims", response_model=ClaimResult, status_code=201)
def claim_zone(
    shift_id: UUID,
    data: ClaimInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"shift_claim:{user['id']}", 60):
        raise Problem(429, "claim_limited", "Claim quota reached.")
    return shifts.claim(shift_id, data, user["id"], key)


@router.get("/{shift_id}/claims", response_model=list[ClaimItem])
def list_claims(shift_id: UUID, _user=Depends(current_user)):
    return shifts.list_claims(shift_id)


@router.get("/{shift_id}/claims/{claim_id}", response_model=ClaimResult)
def claim_detail(shift_id: UUID, claim_id: UUID, _user=Depends(current_user)):
    return shifts.claim_detail(shift_id, claim_id)
