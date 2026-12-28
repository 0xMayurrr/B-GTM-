"""Pydantic request/response schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from .config import allowed_packages, max_daily_limit


class LoginRequest(BaseModel):
    password: str


class CampaignCreate(BaseModel):
    id: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(..., min_length=2, max_length=160)
    region: str = Field(default="Dubai, UAE", max_length=120)
    country: str = Field(default="UAE", max_length=80)
    city: str = Field(default="Dubai", max_length=80)
    niches: list[str] = Field(default_factory=lambda: ["Real Estate Agencies"])
    icp_criteria: dict[str, Any] = Field(default_factory=dict)
    package: str = "Growth"
    daily_limit: int = 20
    approved_templates: list[dict[str, Any]] = Field(default_factory=list)
    consent_basis: str = ""

    @field_validator("package")
    @classmethod
    def check_package(cls, v: str) -> str:
        if v not in allowed_packages():
            raise ValueError(f"package must be one of {allowed_packages()}")
        return v

    @field_validator("daily_limit")
    @classmethod
    def check_limit(cls, v: int) -> int:
        cap = max_daily_limit()
        if v < 1 or v > cap:
            raise ValueError(f"daily_limit must be 1..{cap} (locked policy)")
        return v


class CampaignUpdate(BaseModel):
    name: str | None = None
    region: str | None = None
    country: str | None = None
    city: str | None = None
    niches: list[str] | None = None
    icp_criteria: dict[str, Any] | None = None
    package: str | None = None
    daily_limit: int | None = None
    approved_templates: list[dict[str, Any]] | None = None
    consent_basis: str | None = None

    @field_validator("daily_limit")
    @classmethod
    def check_limit(cls, v: int | None) -> int | None:
        if v is None:
            return v
        cap = max_daily_limit()
        if v < 1 or v > cap:
            raise ValueError(f"daily_limit must be 1..{cap} (locked policy)")
        return v


class LeadUpdate(BaseModel):
    contact_eligibility_status: str | None = None
    email_verification_status: str | None = None
    consent_basis: str | None = None
    research_notes: list[str] | None = None


class SettingsUpdate(BaseModel):
    mode: str | None = None
    ai_provider: str | None = None
    ai_model: str | None = None
    ai_base_url: str | None = None
    ai_temperature: float | None = None
    discovery_max_results: int | None = None
    sender_identity: str | None = None
    postal_address: str | None = None
    notes: str | None = None

    @field_validator("mode")
    @classmethod
    def check_mode(cls, v: str | None) -> str | None:
        if v is not None and v not in ("mock", "live"):
            raise ValueError("mode must be mock or live")
        return v

    @field_validator("ai_provider")
    @classmethod
    def check_provider(cls, v: str | None) -> str | None:
        if v is not None and v not in ("none", "opencode", "openai-compatible", "gemini"):
            raise ValueError("ai_provider must be none, opencode, openai-compatible, or gemini")
        return v


class ModelPoolUpdate(BaseModel):
    assignments: dict[str, str] | None = None
    fallback_order: list[str] | None = None
    max_attempts: int | None = None
    timeout_seconds: int | None = None


class ModelProbeRequest(BaseModel):
    model_id: str | None = None


class IcpFromUrlRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=400)


class PipelineUpdate(BaseModel):
    stage: str = Field(..., min_length=2, max_length=32)
    reason: str = Field(default="", max_length=240)
    deal_value_usd: float | None = Field(default=None, ge=0)
    revenue_collected_usd: float | None = Field(default=None, ge=0)


class SuppressionCreate(BaseModel):
    email_or_domain: str = Field(..., min_length=3, max_length=255)
    reason: str = Field(default="manual")
    source: str = Field(default="dashboard")
    notes: str = ""


class ApprovalValidateRequest(BaseModel):
    campaign_id: str | None = None


class CampaignOut(BaseModel):
    id: str
    name: str
    region: str
    country: str
    city: str
    niches: list[str]
    icp_criteria: dict[str, Any]
    package: str
    daily_limit: int
    approved_templates: list[dict[str, Any]]
    approval_record_id: str
    approved_instantly_campaign_id: str
    consent_basis: str
    status: str
    mode: str
    last_error: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    started_at: datetime | None = None
    paused_at: datetime | None = None
    stopped_at: datetime | None = None
