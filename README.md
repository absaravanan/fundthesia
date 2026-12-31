# Fundthesia — Self-hosted AI research and portfolio monitoring

Fundthesia helps investment analysts and research teams track public news and filings, verify claims against original sources, and see which fund holdings a development could affect.

It groups related updates into a single event and uses AI to draft reports with citations. You can follow each citation to the exact passage behind a finding.

[Try the local demo](#quickstart) · [Watch the walkthrough (4:57)](docs/media/fundthesia-demo.mp4) · [Download captions](docs/media/fundthesia-demo.srt) · [Documentation](docs/README.md)

[![Fundthesia demo showing an IREN finding, the supporting source passage, fund holdings and a research report](docs/media/fundthesia.gif)](docs/media/fundthesia-demo.mp4)

## What can I do with Fundthesia?

Suppose a company you follow announces a new project. Your team wants to know what the company committed to and which funds might be affected.

1. **Research** — Open the finding and check the dates, figures, and wording in the original announcement.
2. **Portfolio** — Check which funds disclosed a holding in the company and when. If a fund lists only its top holdings, its exposure to other companies remains unknown.
3. **Reports** — Review the evidence, what remains uncertain, and what to investigate next.

## Quickstart

Run the demo locally with Git, Docker Compose v2, and Make. **No API keys are required.**

```sh
git clone https://github.com/absaravanan/fundthesia.git
cd fundthesia
cp .env.example .env
make demo
```

Open [localhost:5174](http://localhost:5174) and choose **Open demo workspace**. In **Research**, select **90 days**, open the **IREN** finding, and follow a citation. Then compare Global Technology Leaders and Global Multi Asset in **Portfolio**.

The demo uses a [historical snapshot](data/demo-manifest.json) with incomplete coverage. It fetches no live updates and uses only cached AI responses. New questions may stay pending.

- Stop with `docker compose -p fundthesia-demo --profile core stop`.
- Resume with `make demo-start`. The initial `make demo` command refuses to overwrite an existing database.

## Can I track my own companies or research topics?

Yes. [Configure a workspace](docs/WORKSPACE_USAGE.md) to choose what to follow, [connect sources](docs/HISTORICAL_COLLECTION.md), and [import fund holdings](docs/PORTFOLIO_DELIVERY.md). Live providers may charge for requests. Set spending limits before enabling collection and keep demo credentials local.

## Learn more

[Deployment](deploy/README.md) · [System design](docs/DESIGN.md) · [Evaluation results and limitations](docs/EVALUATION_REPORT.md) · [Contributing](CONTRIBUTING.md)

Fundthesia code is available under the [MIT License](LICENSE). Third-party documents, captured source material, and fund disclosures retain their respective rights and terms.
