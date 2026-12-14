# Examples

Worked example inputs and a second formatter, so the skill is fully rounded. The
**full end-to-end worked run** (a real multi-repo AVM-Terraform project: gather →
store → validate → digest → render) lives in [`../samples/`](../samples/) — start
there to see the structured product (`digest_view.json`) and a rendered digest.
The committed test fixtures in [`../fixtures/`](../fixtures/) are the byte-stable
golden bundles the suite runs against.

## Inputs you provide

| File | What it is | Used by |
|------|-----------|---------|
| [`manifest.json`](manifest.json) | A small multi-repo project manifest (project, window, repos[]), with the Azure people defaults (`affiliation`: home orgs `Azure` and `microsoft`, home name `Microsoft`, email domain `microsoft.com`) and the workspace's people registry shared by every stream (`people`: `../people.json`, relative to the manifest; USAGE §2.1, §5.7). | `python3 gather.py --manifest examples/manifest.json --store …` (or generate one with `manifest_from_index.py`). |
| [`community-call.vtt`](community-call.vtt) | A community-call transcript (WebVTT) with header metadata, `<v>` speaker tags, cue timings, and a rolling-caption duplicate — exercises every strip path. | `python3 transcript.py examples/community-call.vtt` → the **Community call highlights** report section. |
| [`streams.json`](streams.json) | The scheduled runner's streams file: workspace, the shared people registry, and one entry per followed stream: AVM Bicep, AVM Terraform (a manifest), Bicep, Deployment stacks, and the two landing-zone groups as manifest streams (Enterprise Landing Zones, AI Landing Zones), plus the `token` block, which selects the app route (`"store": "app"`, a placeholder client id, the private key file's path). Schema: `docs/SCHEDULING.md` §3. | `python3 schedule.py run --streams streams.json` (nightly), `schedule.py latest …` (the report step), `schedule.py token app-check …` (once, to prove the app route; §7.1). Only with a personal-token store (`"store": "keychain"` or `"env-file"`, set in the file first): `schedule.py token renew …` weekly (§7.2). |
| [`manifests/`](manifests/) | The two group manifests the streams file names: `enterprise-lz.json` (`Azure/Enterprise-Scale`, `Azure/alz-bicep-accelerator`, `Azure/Azure-Landing-Zones`, `Azure/Azure-Landing-Zones-Library`) and `ai-lz.json` (`Azure/AI-Landing-Zones`, `Azure/agent-landing-zone`, `Azure-Samples/ai-hub-gateway-solution-accelerator`). Copy each to `<workspace>/<stream>/manifest.json`; the runner replaces the window and the people registry per run. | `docs/SCHEDULING.md` §9 |
| [`launchd/`](launchd/), [`cron/`](cron/) | Templates for the nightly job: a macOS LaunchAgent plist with its wrapper, and a crontab line with its wrapper. Both wrappers follow the streams file's `token` block through `schedule.py token where`: nothing to read on the app route, else the keychain item or the env file it names. Not installed by any code; `docs/SCHEDULING.md` §9–11. | `launchctl bootstrap gui/$(id -u) …`, `crontab -e` |
| [`series.json`](series.json) | A two-installment series index (version 2: one entry per window, in window order). | `python3 link.py <view> --series examples/series.json` → the **Since last installment** section. |

There is no per-project config file: owner/repo, `--branches`, `--clone-dir` and the
store path are gather flags (or manifest fields), and a transcript is passed explicitly
(`/activity … --transcript PATH`, or `transcript.py PATH`).

## Output → other formatters

The pipeline's product is the **structured, fully-sourced view** (see
[`../BUNDLE.md`](../BUNDLE.md) → *Output contract for downstream formatters*). The
Markdown report is one renderer; the view is a stable, versioned contract any
formatter can consume:

- [`../samples/build_report.py`](../samples/build_report.py) — the structural
  Markdown skeleton renderer (deterministic, no narrative).
- [`formatters/shipped_changelog.py`](formatters/shipped_changelog.py) — a second,
  minimal formatter (a "shipped" changelog grouped by repo), to show the same view
  drives different outputs:
  ```bash
  python3 examples/formatters/shipped_changelog.py samples/digest_view.json
  ```
  It checks the view carries the contract keys and fails loudly otherwise.
