# Fundthesia architecture diagrams

Two editable SVG plates are embedded as landscape pages 2–3 of the ten-page system design PDF. Import either SVG into Figma; boxes, paths and text remain vector elements. No Figma account or external design service was used.

- `fundthesia-platform-architecture.svg`: full platform, core boundary, optional infrastructure, external evidence and providers.
- `fundthesia-research-flow.svg`: logical evidence flow, review/repair, investigation, fund implications, reports and alerts. This is not a literal rendering of the workflow DAG; the preset defines execution order.

Regenerate from the repository root with Python containing `reportlab` and `pypdf`:

```sh
python3 scripts/build-system-design.py
```

The single deliverable is `output/pdf/fundthesia-system-design.pdf`, including both architecture pages. The builder also maintains repository source in `docs/DESIGN.md` and the SVGs; intermediate PDFs stay under `tmp/pdfs/`. Edit diagram geometry in `scripts/system_design_diagrams.py`; edit the remaining document content in `scripts/build-system-design.py`.

## Implementation anchors checked

| Diagram component / relationship | Code authority |
| --- | --- |
| Product navigation and workspace-independent names | `ui/src/product.ts` |
| API, workspace context, product and console routers | `backend/main.py`, `backend/api/__init__.py` |
| API defers jobs; worker executes queues | `backend/infra/jobs/app.py`, `backend/worker.py` |
| Workflow presets, execution, checkpointing and config | `backend/services/workflow/engine.py`, `backend/services/workflow/preset.py` |
| Agent tools, trust scope, gateway calls and approvals | `backend/services/agents_v2/runner.py` |
| Shared model gateway and OpenRouter adapter | `backend/services/llm/gateway.py` |
| Local blobs or explicitly configured S3 storage | `backend/services/files/blobs.py` |
| Core vs optional infrastructure | `docker-compose.yaml` |
| Semantic processing and optional pre-publication investigation | `backend/packs/frontier/presets/frontier_events.yaml`, `backend/services/insights/semantic.py`, `backend/services/insights/investigation.py` |
| Publication, structured reports and transport | `backend/services/insights/structured_report.py`, `backend/services/delivery/outbox.py` |
| Portfolio imports and model-owned implications | `backend/services/portfolio/imports.py`, `backend/services/insights/implications.py` |

## Validation

After rebuilding, check that the PDF has ten pages. Pages 2–3 contain the landscape diagrams. The other pages are portrait. Compare the diagram labels with the implementation paths above.
