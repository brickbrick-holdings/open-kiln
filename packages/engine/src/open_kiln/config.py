"""Strict typed IR configuration; malformed nodes never reach the executor."""
from typing import Any, Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator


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


class Deduplicate(Config):
    key_columns: list[str] = Field(min_length=1, max_length=100)
    keep: Literal['first', 'last', 'latest_by_column'] = 'first'
    latest_by_column: str | None = Field(default=None, validation_alias=AliasChoices('latest_by_column', 'order_column'))
    quarantine_dataset_name: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator('key_columns')
    @classmethod
    def valid_keys(cls, columns):
        if len(set(columns)) != len(columns) or any(not c.strip() or c == '_lineage' for c in columns):
            raise ValueError('Choose distinct, nonempty key columns other than _lineage')
        return columns

    @model_validator(mode='after')
    def valid_latest(self):
        if self.keep == 'latest_by_column' and (not (self.latest_by_column or '').strip() or self.latest_by_column == '_lineage'):
            raise ValueError('latest_by_column requires a nonempty ordering column other than _lineage')
        if self.quarantine_dataset_name is not None and not self.quarantine_dataset_name.strip():
            raise ValueError('Quarantine dataset name must not be blank')
        return self


class WriteDataset(Config):
    dataset_name: str = Field(min_length=1, max_length=200, validation_alias=AliasChoices('dataset_name', 'name'))
    mode: Literal['replace', 'append', 'upsert'] = 'replace'
    primary_key: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode='after')
    def valid_target(self):
        if not self.dataset_name.strip() or (self.primary_key is not None and (not self.primary_key.strip() or self.primary_key == '_lineage')):
            raise ValueError('Provide a nonblank target dataset and a valid primary key')
        return self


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


NODE_CONFIGS = {'filter': Filter, 'join': Join, 'aggregate': Aggregate, 'formula': Formula, 'regex': Regex, 'http': HTTP, 'deduplicate': Deduplicate, 'write_dataset': WriteDataset, 'write_ontology': Write, 'ai_extract': AIExtract, 'ai_enrich': AIEnrich, 'ai_classify': AIClassify}
