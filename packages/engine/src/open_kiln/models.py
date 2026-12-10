"""Public request schemas. Workflow config validation lives with the executor."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .config import NODE_CONFIGS


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid')


class WorkspaceSpec(Model):
    name: str = Field(min_length=1, max_length=200)


class RowsSpec(WorkspaceSpec):
    rows: list[dict[str, Any]] = Field(max_length=100000)
    primary_key: str | None = None
    mode: Literal['replace', 'append', 'upsert'] = 'replace'
    dataset_id: str | None = None


class SourceSpec(WorkspaceSpec):
    kind: Literal['rest', 'sqlite', 'postgres', 'webhook', 'sheets']
    config: dict[str, Any]


class Property(Model):
    name: str = Field(min_length=1)
    source_column: str = Field(min_length=1)
    type: Literal['string', 'integer', 'number', 'boolean', 'date']
    required: bool = False


class ObjectTypeSpec(WorkspaceSpec):
    dataset_id: str
    primary_key: str
    properties: list[Property]


class LinkTypeSpec(WorkspaceSpec):
    source_type_id: str
    target_type_id: str
    source_property: str
    target_property: str
    cardinality: Literal['1:1', '1:N', 'M:N']
    match: Literal['exact', 'fuzzy'] = 'exact'
    threshold: float = Field(default=.85, ge=0, le=1)


class ActionTypeSpec(WorkspaceSpec):
    execution_mode: Literal['draft_review', 'auto'] = 'draft_review'
    object_type_id: str
    kind: Literal['update', 'webhook', 'workflow']
    config: dict[str, Any]


class ActionRequest(Model):
    record_id: str
    draft_only: bool = False
    parameters: dict[str, Any] = Field(default_factory=dict)


class Position(Model):
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)


class Node(Model):
    position: Position | None = None
    execution_mode: Literal['draft_review', 'auto'] = 'draft_review'
    id: str = Field(min_length=1, max_length=100)
    type: Literal['filter', 'join', 'aggregate', 'formula', 'regex', 'deduplicate', 'write_dataset', 'http', 'write_ontology', 'ai_extract', 'ai_classify', 'ai_enrich']
    label: str
    inputs: list[str] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode='after')
    def validate_config(self):
        self.config = NODE_CONFIGS[self.type].model_validate(self.config).model_dump(by_alias=True, exclude_none=True)
        return self


class ROISettings(Model):
    minutes_per_record: float = Field(default=0, ge=0, le=10080, allow_inf_nan=False)
    labor_hourly_usd: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)


class IngestTrigger(Model):
    type: Literal['on_ingest']
    dataset_id: str = Field(min_length=1, max_length=200)


class CronTrigger(Model):
    type: Literal['cron']
    schedule: str = Field(min_length=1, max_length=120)
    timezone: str = Field(default='UTC', min_length=1, max_length=100)

    @model_validator(mode='after')
    def validate_cron(self):
        from .cron import validate_schedule
        validate_schedule(self.schedule, self.timezone)
        return self


class WorkflowSpec(WorkspaceSpec):
    roi: ROISettings = Field(default_factory=ROISettings)
    dataset_id: str
    nodes: list[Node] = Field(max_length=100)
    triggers: list[IngestTrigger | CronTrigger] = Field(default_factory=list, max_length=101)

    @model_validator(mode='after')
    def validate_triggers(self):
        inputs = {self.dataset_id} | {n.config['dataset_id'] for n in self.nodes if n.type == 'join'}
        watched = [t.dataset_id for t in self.triggers if isinstance(t, IngestTrigger)]
        if not set(watched) <= inputs:
            raise ValueError('Ingest triggers must watch a source or joined dataset in this workflow')
        if len(set(watched)) != len(watched) or len(self.triggers) - len(watched) > 1:
            raise ValueError('Use one cron schedule and at most one ingest trigger per input dataset')
        return self


class CompileRequest(Model):
    prompt: str = Field(min_length=1, max_length=10000)
    dataset_id: str


class ReplayRequest(Model):
    fresh: bool = False


class ViewSpec(WorkspaceSpec):
    object_type_id: str
    kind: Literal['table', 'board', 'review']
    config: dict[str, Any] = Field(default_factory=dict)


class AISettings(Model):
    provider: Literal['local', 'openai', 'anthropic', 'gemini', 'deepseek', 'openrouter']
    base_url: str
    model: str = Field(min_length=1, max_length=200)
    api_key: str | None = None
