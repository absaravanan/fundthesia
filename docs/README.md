# Fundthesia documentation

[Run the local demo](../README.md#quickstart) or [watch the captioned walkthrough](media/fundthesia-demo.mp4).

| Goal | Guide |
| --- | --- |
| Configure a workspace | [Workspace usage](WORKSPACE_USAGE.md) |
| Understand the pipeline | [System design](DESIGN.md) · [Illustrated PDF](../output/pdf/fundthesia-system-design.pdf) · [Diagram sources](diagrams/README.md) |
| Collect public sources | [Historical collection](HISTORICAL_COLLECTION.md) |
| Work with fund holdings | [Portfolio imports](PORTFOLIO_DELIVERY.md) · [Disclosure refresh](PUBLIC_DISCLOSURE_REFRESH.md) |
| Inspect evaluation results | [Research quality](EVALUATION_REPORT.md) · [Offline scoring](../eval/README.md) · [Workflow and backtest limits](WORKFLOW_AND_BACKTEST_EVALUATION.md) |
| Run a deployment | [Deployment](../deploy/README.md) · [Local preview and backups](LOCAL_PREVIEW.md) |
| Develop locally | [Contributing](../CONTRIBUTING.md) |

## Evaluation in the demo

The bundled database predates the AI evaluation pilot. After the demo is running and backend dependencies are installed, import the saved results from the repository root.

```sh
DATABASE_URL=postgresql+psycopg://frontier:frontier@127.0.0.1:5435/frontier \
LLM_MODE=cache_only backend/.venv/bin/python scripts/import-evaluation-pilot.py \
  --workspace frontier --source-workspace frontier
```

The importer verifies the frozen inputs and can be run again without duplicating results. Open **Quality & evaluation** with an account that has console access. The pilot measures AI judgments on a small historical sample. Human ratings are still pending.
