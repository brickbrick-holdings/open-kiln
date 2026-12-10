# Engine

Run `python -m pytest packages/engine/tests` from the repository root using the engine environment. Start the local stack with `python scripts/dev.py`.

- Add workflow configuration to `config.py`, register the node in `models.py` and implement execution in `workflows.py`. Keep preview and replay semantics explicit for side effects. Update the portable exporter and Studio when changing node behavior.
- Resolve workspace ownership before reading or changing a record; write through the injected store and its transaction. Preserve source and run lineage.
- Provider adapters in `ai.py` validate structured output locally. Route all outbound connections through the engine's checked transport and redact credentials from responses and traces.
- Build public Markdown from repository wiki pages. Keep raw rows, connector settings, prompts and API keys out of workspace context.
