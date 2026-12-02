from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.enums import ShiftState


class ShiftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID
    capacity: int = Field(ge=1, le=50)
    selected_profiles: list[Annotated[str, Field(pattern=r"^R[1-6]$")]] = Field(min_length=1, max_length=6)
    zone_size: int = Field(6, ge=1, le=24)
    zone_step: int = Field(3, ge=1, le=24)

    @model_validator(mode="after")
    def check(self):
        if len(set(self.selected_profiles)) != len(self.selected_profiles):
            raise ValueError("Residue profiles must not repeat.")
        if self.zone_step > self.zone_size:
            raise ValueError("zone_step must not exceed zone_size so neighbouring zones overlap.")
        return self


class RecordReading(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    position: int = Field(ge=1, le=200)
    speck_count: int = Field(ge=0, le=100)
    cloth_drag_n: float = Field(ge=0.01, le=15)
    coverage_pct: float = Field(ge=0, le=100)


class RecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    board: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    total_residue_area: float = Field(ge=0, le=20000)
    readings: list[RecordReading] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique_positions(self):
        positions = [reading.position for reading in self.readings]
        if len(set(positions)) != len(positions):
            raise ValueError("Positions must be unique within a pre-wipe record.")
        return self


class ClaimInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    zone_id: str = Field(min_length=1, max_length=80)


class ShiftItem(BaseModel):
    id: UUID
    run_id: UUID
    capacity: int
    selected_profiles: list[str]
    zone_size: int
    zone_step: int
    state: ShiftState
    seq: int
    created_at: datetime


class ShiftDetail(ShiftItem):
    plan: dict[str, Any]
    readings: list[dict[str, Any]]
    claims: list[dict[str, Any]]


class RecordResult(BaseModel):
    record_id: UUID
    shift_id: UUID
    seq: int
    state: ShiftState
    plan: dict[str, Any]


class ClaimItem(BaseModel):
    id: UUID
    seq: int
    zone_id: str
    board: str
    workstation: int
    claimed_by: str
    created_at: datetime


class ClaimResult(BaseModel):
    claim: ClaimItem
    as_of: dict[str, Any]
