---
name: jev-questions
description: "Use when asking Jev (System One) for typed judgments: atomic question design, batched jev_evaluate calls, truth tables, thresholds and calibration."
---

# Designing Jev questions

Jev is a **decision model**, not a chat model. Send one `state` plus typed `questions`;
get calibrated answers back (Noul yes/no, Choice over options, Score over ordered levels).
It writes no prose and does no multi-step reasoning — that is the main model's job.

## The one rule

**Jev makes judgments; code makes the decision.** Write the truth table first, ask atomic
questions that feed it, and define what "unsure" means (threshold) before acting.

## When to use Jev

Good fits: yes/no gates, classification over a fixed option set, selecting one item from a
code-built list, rubric severity/risk scoring, several triage questions in one call.
Bad fits: drafting prose, plans, open-ended reasoning, anything where the answer is a long
explanation — use the normal model.

## Using `jev_evaluate`

One call can carry several questions about the same state. Prefer one batched call over many.
`state` can be a string or a JSON object. Put dates and known facts in `state`; Jev has no
clock and no memory. Do not silently truncate a long state — shorten it deliberately or
raise `max_payload_bytes`.

Question shapes:

```json
{
  "state": {"text": "Remind me tomorrow at 8 to call the marina about the J/105 slip."},
  "questions": {
    "actionable": {"type": "noul", "instructions": "Does this ask for an action to be performed?"},
    "intent": {
      "type": "choice",
      "instructions": "What kind of action is requested?",
      "criteria": {
        "reminder": "A time-based reminder or alarm",
        "calendar": "A calendar event or meeting",
        "note": "A note to keep, not an action now",
        "research": "Open-ended research or comparison"
      }
    },
    "risk": {
      "type": "score",
      "instructions": "How costly would a wrong action be?",
      "criteria": [
        "Harmless or trivially undone.",
        "Recoverable with modest effort.",
        "External or hard to reverse: sending, deleting, paying or changing an account."
      ]
    }
  }
}
```

- **Noul** (`yes/no`): `{"type": "noul", "instructions": "..."}` — returns a yes probability.
  Describe the false side as a concrete situation, not "not X".
- **Choice**: criteria is an object mapping option -> short description (or a list of options).
  Options must be mutually exclusive and cover the realistic cases. Put unknown/escalate in
  the menu rather than assuming one exists.
- **Score**: criteria is an ordered list of standalone level descriptions, lowest first.
  Three to five concrete levels usually work best.
- **Always bundle** independent questions on the same state in ONE call; state is paid once
  and the call is fast (~0.1–0.2 s, fractions of a cent).
- **Presets**: `task_triage`, `next_step`, `relevance` are built in; use them when they fit
  instead of rewriting the same questions.

## Turn answers into decisions

Example for a voice-note router:

| Signal | Route |
|---|---|
| `actionable` < 0.5 | Store as a note only |
| intent in deterministic set and `needs_agent` < threshold | Call the deterministic handler |
| `needs_agent` high or intent is research/message/unknown | Hand to the full Hermes agent |
| risk high or confidence below threshold | Ask the user / require approval |

Write thresholds in code and calibrate them on judged samples; never let the model choose
its own threshold. If an API call fails, surface the error; never turn an error into a "no".

## Pitfalls

- Confidence is not accuracy — it measures how peaked the distribution is. Swap Jev for a
  constant on a sample; if the outcome doesn't change, the question is decorative.
- One judgment per question. Split anything joined by "and"/"or".
- Don't ask Jev to reason through a chain; decompose into atomic questions and combine them.
- Log the exact request/answer when calibrating; keep private state out of logs unless
  intended. `log_decisions` stores answers, not the state text.
- OpenCode Go decision calls are billed at list price against the Go allowance (no Go
  discount). Models: `jev-1.16`, `jev-1.14`, `jev-1.13`.
