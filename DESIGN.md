# Open Kiln design system

The product is an operator workbench: operators bring data in, give it meaning, transform it, and inspect the result. The pinned brief governs this implementation; the subagent uses that settled brief directly rather than reopening a visual interview.

## Direction

Warm paper, instrument precision. A persistent workspace/navigation rail anchors a broad working surface and a narrower contextual inspector. Lists, schema rules, and the actual input → transform → output path are the signature, not ornamental metrics. The visual risk is density: compact measurements coexist with clearly separated tasks and forgiving forms. Tablet and mobile stack those panes rather than shrinking a desktop canvas.

## Tokens

- Paper `#FAF9F6`, inset paper `#F1F0EC`, ink `#111214`, secondary ink `#62625C`, rule `#D5D5CD`, brick `#D94E28`.
- Inter, self-hosted through Fontsource, for readable compact UI. IBM Plex Mono, self-hosted, for IDs, values, revisions, timestamps and source code.
- Spacing 4, 8, 12, 16, 24, 32, 48 pixels. 1px rules, 3px control corners, no floating shadows or decorative cards.
- Brick identifies the current module, selected graph state and an execution trigger. Errors and outcomes always have text, independent of color.
- Buttons have explicit verbs. Structured fields are primary; JSON is an inspectable engineering escape hatch.
- Focus uses a visible 2px brick outline. Motion is a short control-state transition only, disabled under reduced-motion preference.

## Surface contract

All five modules use real workspace-scoped API data. Counts are response values. Empty states invite the next real operation. Fictional sample data appears only after the explicitly labeled seed action. Credentials live in session memory; provider keys are write-only and the saved state is redacted by the engine. Run views expose immutable input revision, step inputs/outputs, schema change, errors, AI traces and replay receipts.

## Layout

Desktop: 208px workspace rail, fluid work area, 300–360px inspector where needed. Page headers combine the current object name with its useful actions. A metadata strip uses real timestamps, counts and revisions. Tables scroll in their own region. Flow canvases are optional visualizations alongside an accessible synchronized step list.

Mobile: primary navigation becomes a horizontal strip; collection lists become compact selectors; editors, data and evidence stack in reading order. Controls keep a 36px minimum target and selected state remains textual.
