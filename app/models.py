from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator

from app.config import VALID_DOMAINS, ISO_639_1_CODES


class DomainEnum(str, Enum):
    LEGAL = "法律"
    TECHNICAL = "技术"
    PRODUCT = "产品"
    MARKETING = "营销"
    GENERAL = "通用"


class TranslationUnit(BaseModel):
    id: str = Field(default_factory=lambda: datetime.now().strftime("%Y%m%d%H%M%S%f"))
    source_text: str
    target_text: str
    source_lang: str = Field(..., pattern=r'^[a-z]{2}$')
    target_lang: str = Field(..., pattern=r'^[a-z]{2}$')
    domain: DomainEnum = DomainEnum.GENERAL
    project_id: str
    translator_id: str
    created_at: datetime = Field(default_factory=datetime.now)
    usage_count: int = 0
    quality_score: float = Field(0.5, ge=0, le=1)
    version: int = 1
    parent_id: Optional[str] = None
    normalized_source: str = ""

    @field_validator("source_lang", "target_lang")
    @classmethod
    def validate_language_code(cls, v: str) -> str:
        if v not in ISO_639_1_CODES:
            raise ValueError(f"Language code {v} not in supported list: {ISO_639_1_CODES}")
        return v


class TermEntry(BaseModel):
    id: str = Field(default_factory=lambda: datetime.now().strftime("%Y%m%d%H%M%S%f"))
    source_term: str
    target_term: str
    source_lang: str
    target_lang: str
    domain: Optional[DomainEnum] = None
    usage_count: int = 0
    created_at: datetime = Field(default_factory=datetime.now)


class MatchResult(BaseModel):
    source_text: str
    target_text: str
    similarity: float
    domain: str
    project_id: str
    tu_id: str
    quality_score: float
    usage_count: int
    match_type: str
    term_overrides: Optional[List[Dict[str, str]]] = None


class MatchRequest(BaseModel):
    source_text: str
    source_lang: str
    target_lang: str
    context_hits: Optional[List[str]] = None
    domain: Optional[DomainEnum] = None


class AdoptionRequest(BaseModel):
    tu_id: str
    translator_id: str
    project_id: str
    action: str = Field(..., pattern=r'^(adopt|modify|reject)$')
    modified_target: Optional[str] = None
    quality_score: Optional[float] = None


class AdoptionRecord(BaseModel):
    id: str = Field(default_factory=lambda: datetime.now().strftime("%Y%m%d%H%M%S%f"))
    tu_id: str
    translator_id: str
    project_id: str
    action: str
    timestamp: datetime = Field(default_factory=datetime.now)


class AlignmentResult(BaseModel):
    success: List[Dict[str, Any]]
    failed: List[Dict[str, Any]]


class ImportResult(BaseModel):
    total: int
    success: int
    failed: int
    alignment: Optional[AlignmentResult] = None
    failed_items: List[Dict[str, Any]] = []


class StatsResponse(BaseModel):
    total_tus: int
    by_domain: Dict[str, int]
    top_translators: List[Dict[str, Any]]
    project_reuse_rates: List[Dict[str, Any]]


class TranslatorStats(BaseModel):
    translator_id: str
    week_start: str
    week_end: str
    adoption_rate: float
    time_saved_seconds: float
    hit_count: int
    total_count: int


class ProjectStats(BaseModel):
    project_id: str
    reuse_rate: float
    tu_count: int
    total_sentences: int
