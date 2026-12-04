from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import Role


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def strong_enough(cls, v: str) -> str:
        if not any(c.isalpha() for c in v) or not any(c.isdigit() for c in v):
            raise ValueError("Password must contain a letter and a number")
        return v

    @field_validator("email")
    @classmethod
    def lower(cls, v: str) -> str:
        return v.lower()

    @field_validator("name")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(ApiModel):
    id: str
    email: str
    name: str
    role: Role
    created_at: datetime = Field(serialization_alias="createdAt")


class SessionOut(BaseModel):
    token: str
    user: UserOut


class RoleIn(BaseModel):
    role: Role


class ConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    dsn: str = Field(min_length=12, max_length=2000, description="postgresql://user:password@host:5432/dbname")


class ConnectionOut(ApiModel):
    id: str
    name: str
    display_target: str = Field(serialization_alias="displayTarget")
    created_at: datetime = Field(serialization_alias="createdAt")


class AnalyzeIn(BaseModel):
    connection_id: str = Field(alias="connectionId", min_length=1, max_length=40)
    sql: str = Field(min_length=1, max_length=50_000)
    analyze: bool = Field(default=True, description="Run EXPLAIN ANALYZE (executes the query, read-only) vs plain EXPLAIN")
    advise: bool = Field(default=True, description="Run what-if index analysis")


class AnalysisSummary(ApiModel):
    id: str
    connection_id: str = Field(serialization_alias="connectionId")
    sql: str
    fingerprint: str
    total_cost: float = Field(serialization_alias="totalCost")
    execution_ms: float | None = Field(serialization_alias="executionMs")
    warning_count: int = Field(serialization_alias="warningCount")
    best_improvement_pct: float | None = Field(serialization_alias="bestImprovementPct")
    created_at: datetime = Field(serialization_alias="createdAt")


class AnalysisOut(ApiModel):
    id: str
    connection_id: str = Field(serialization_alias="connectionId")
    connection_name: str = Field(serialization_alias="connectionName")
    sql: str
    fingerprint: str
    plan: dict[str, Any]
    total_cost: float = Field(serialization_alias="totalCost")
    execution_ms: float | None = Field(serialization_alias="executionMs")
    planning_ms: float | None = Field(serialization_alias="planningMs")
    warnings: list[dict[str, Any]]
    recommendations: list[dict[str, Any]]
    created_at: datetime = Field(serialization_alias="createdAt")


class SlowLogIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)


class SlowQueryOut(ApiModel):
    id: str
    fingerprint: str
    normalized_sql: str = Field(serialization_alias="normalizedSql")
    example_sql: str = Field(serialization_alias="exampleSql")
    calls: int
    total_ms: float = Field(serialization_alias="totalMs")
    mean_ms: float = Field(serialization_alias="meanMs")
    p95_ms: float = Field(serialization_alias="p95Ms")
    max_ms: float = Field(serialization_alias="maxMs")


class SlowLogSummary(ApiModel):
    id: str
    name: str
    entry_count: int = Field(serialization_alias="entryCount")
    total_ms: float = Field(serialization_alias="totalMs")
    query_count: int = Field(serialization_alias="queryCount")
    created_at: datetime = Field(serialization_alias="createdAt")


class SlowLogOut(SlowLogSummary):
    queries: list[SlowQueryOut]


class Page[T](BaseModel):
    data: list[T]
    page: int
    page_size: int = Field(serialization_alias="pageSize")
    total: int
    total_pages: int = Field(serialization_alias="totalPages")
