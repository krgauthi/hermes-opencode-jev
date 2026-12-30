# opencode-jev

![opencode-jev: Hermes OpenCode Jev — Noul, Choice and Score over OpenCode Go](assets/banner.jpg)

Explicit Jev (TypeSafe System One) decision tool for Hermes Agent, backed by **OpenCode Go**.
It gives the agent one typed tool, `jev_evaluate`, plus a bundled question-design skill.
Jev returns probabilities and typed answers; your code and the main model decide what to do.

- **No TypeSafe/OpenRouter account needed** — uses your existing `OPENCODE_GO_API_KEY`.
- **One batched call** — ask several atomic `noul` / `choice` / `score` questions about the same state.
- **Advisory by design** — no hooks, no automatic gating, no model routing changes.
- **Standard library only** — no extra Python dependencies.

## Install

Once listed in the Hermes plugin catalog:

```bash
hermes plugins install opencode-jev --enable
```

For local development, install from this checkout:

```bash
hermes plugins install /path/to/hermes-opencode-jev --enable
```

Set the key in the active profile if you do not already have it:

```bash
# e.g. add to the profile's .env
OPENCODE_GO_API_KEY=...
```

## Tool

`jev_evaluate` takes:

| Argument | Required | Description |
|---|---|---|
| `state` | yes | String or JSON object with everything the judgment needs. Dates and facts go here; Jev has no clock or memory. |
| `questions` | one of | Map of `question_id -> {type, instructions, criteria?}`. Types: `noul`, `choice`, `score`. |
| `preset` | one of | Built-in question set: `task_triage`, `next_step`, or `relevance`. |

Returns `ok`, `model`, `answers`, `latency_ms`, raw `usage`, and a compact `billing` block
(`source`, `list_cost_usd`, `allowance_usd`) parsed from OpenCode Go's usage response.
Errors return a tool error and never fabricate a "no".

Example call:

```json
{
  "state": {"goal": "Delete the file shopping.md", "app": "Files"},
  "questions": {
    "exists": {"type": "noul", "instructions": "Is a file named shopping.md visible?"},
    "owner": {
      "type": "choice",
      "instructions": "Which skill should handle this?",
      "criteria": {"files": "Local file operations", "shell": "Terminal commands", "ask": "Need the user"}
    },
    "risk": {
      "type": "score",
      "instructions": "How risky is acting without confirmation?",
      "criteria": ["Easily undone", "Recoverable with effort", "Irreversible or external"]
    }
  }
}
```

## Settings

`plugins.entries.opencode-jev.settings`:

| Key | Default | Meaning |
|---|---|---|
| `model_name` | `jev-1.16` | OpenCode Go decision model (`jev-1.16`, `jev-1.14`, `jev-1.13`). |
| `timeout_s` | `30` | Request timeout, 5–120 seconds. |
| `max_questions` | `20` | Max questions per call, 1–64. |
| `max_payload_bytes` | `65536` | Refuse larger requests rather than truncating state silently. |
| `log_decisions` | `false` | Append compact JSONL records (answers, no state text) to `<plugin-data>/decisions.jsonl` (mode 0600). |

## Bundled skill

`opencode-jev:jev-questions` covers atomic question design, truth tables, thresholds,
calibration and pitfalls. Load it with `skill_view("opencode-jev:jev-questions")`.

## Privacy and billing

- Each tool call sends `state` and `questions` with your `OPENCODE_GO_API_KEY` to
  `https://opencode.ai/inference/go/systemone/v1/systemone` (OpenCode Go). Do not put
  secrets in `state` unless you intend to send them to that endpoint.
- Decision calls use the Go allowance at **list price** with no Go discount; usage is
  reported in the tool result and in OpenCode Go's usage meter. Model pricing and limits
  can change — check the OpenCode Go docs.
- No telemetry. The key is read from the active Hermes profile through the SDK secret
  scope and is never logged. The optional decision log contains answers and question
  metadata, never the `state` text or the key.
- Images and `box` questions are not supported in this version.

## Development

```bash
hermes plugins manifest . --check
hermes plugins validate . --require-sdk --install-deps
/opt/hermes/.venv/bin/python -m unittest discover -s tests -v
```

## Layout

```
plugin.yaml
__init__.py          # Plugin(), jev_evaluate tool, skill registration, logging
client.py            # payload validation + stdlib HTTPS request to OpenCode Go
presets.py           # task_triage / next_step / relevance question sets
skills/jev-questions/SKILL.md
tests/test_plugin.py
```

## License

MIT
