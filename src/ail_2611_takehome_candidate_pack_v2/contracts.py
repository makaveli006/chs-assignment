from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


Hazard = Literal["smoke", "burning_smell", "sparks", "gas_or_refrigerant", "water_near_electrics"]
Mode = Literal["live", "replay"]


class TurnFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: str | None = None
    contact_name: str | None = None
    company: str | None = None
    site: str | None = None
    serial: str | None = None
    equipment_description: str | None = None
    issue_summary_en: str | None = None
    symptoms: list[str] = Field(default_factory=list)
    error_codes: list[str] = Field(default_factory=list)
    onset: str | None = None
    business_impact: str | None = None
    condition: Literal["down", "reduced", "routine"] | None = None
    cooling_lost: bool = False
    stock_or_life_at_risk: bool = False
    hazards: list[Hazard] = Field(default_factory=list)
    requested_time: str | None = None
    asks_commercial_terms: bool = False
    asks_own_name: bool = False
    transcript_en: str | None = None


class PhotoFacts(BaseModel):
    serial: str | None = None
    equipment_description: str | None = None
    error_codes: list[str] = Field(default_factory=list)
    description_en: str | None = None


class Transcript(BaseModel):
    text: str = ""
    language: str | None = None
    intelligible: bool = False


class StartConversation(BaseModel):
    sender: str = Field(max_length=40)
    mode: Mode | None = None


class ConfirmVisit(BaseModel):
    visit_at: datetime
    callback_completed: bool = False
