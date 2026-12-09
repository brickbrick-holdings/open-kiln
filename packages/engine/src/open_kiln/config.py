"""Strict typed IR configuration; malformed nodes never reach the executor."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class Config(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Filter(Config):
    column: str = Field(min_length=1)
    operator: Literal['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'is_null']
    value: Any = None


class Join(Config):
    dataset_id: str = Field(min_length=1)
    left_on: str = Field(min_length=1)
    right_on: str = Field(min_length=1)
    how: Literal['left', 'inner']


class Aggregation(Config):
    column: str = ''
    op: Literal['sum', 'count', 'avg', 'min', 'max']
    output_name: str = Field(alias='as', min_length=1)


class Aggregate(Config):
    group_by: list[str]
    aggregations: list[Aggregation]


class Formula(Config):
    column: str = Field(min_length=1)
    expression: str = Field(min_length=1, max_length=2000)


class Regex(Config):
    source_column: str = Field(min_length=1)
    pattern: str = Field(max_length=1000)
    output_column: str = Field(min_length=1)
    group: int = Field(default=0, ge=0, le=100)


class HTTP(Config):
    url: str = Field(min_length=1)
    method: Literal['GET', 'POST']
    output_column: str = Field(min_length=1)
    body_columns: list[str] = Field(default_factory=list)


class Write(Config):
    object_type_id: str = Field(min_length=1)


class AIExtract(Config):
    source_column: str = Field(min_length=1)
    prompt: str = Field(min_length=1, max_length=20000)
    output_schema: dict[str, Any]


class AIEnrich(AIExtract):
    context_type_id: str | None = None
    context_property: str | None = None


class AIClassify(Config):
    source_column: str = Field(min_length=1)
    prompt: str = Field(min_length=1, max_length=20000)
    labels: list[str] = Field(min_length=1, max_length=100)
    threshold: float = Field(ge=0, le=1)


NODE_CONFIGS = {'filter': Filter, 'join': Join, 'aggregate': Aggregate, 'formula': Formula, 'regex': Regex, 'http': HTTP, 'write_ontology': Write, 'ai_extract': AIExtract, 'ai_enrich': AIEnrich, 'ai_classify': AIClassify}
