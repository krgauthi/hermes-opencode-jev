"""Small, generic question sets for the Jev decision tool."""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, dict[str, Any]]] = {
    "task_triage": {
        "actionable": {
            "type": "noul",
            "instructions": (
                "Does the state ask for an action to be performed, rather than only "
                "stating a fact, asking a question, or reporting something already complete?"
            ),
        },
        "task_kind": {
            "type": "choice",
            "instructions": "What kind of request or task is this?",
            "criteria": {
                "question": "A question seeking an explanation or information, not an action on a computer or account.",
                "computer_task": "A concrete task to perform in apps or on this computer.",
                "research": "Open-ended research, comparison, or synthesis across sources.",
                "communication": "Draft or send a message, email, or reply.",
                "note": "A note, reminder, or fact to store rather than act on now.",
            },
        },
        "needs_tools": {
            "type": "noul",
            "instructions": (
                "Would answering or doing this require tools or looking at current "
                "state, rather than replying from general knowledge alone?"
            ),
        },
        "risk": {
            "type": "score",
            "instructions": "How much damage could a wrong action or answer cause?",
            "criteria": [
                "Harmless or easily undone; no external side effects.",
                "Moderately costly mistake, recoverable with effort.",
                "Serious or irreversible external effect, such as sending, deleting, paying, or changing account state.",
            ],
        },
    },
    "next_step": {
        "done": {
            "type": "noul",
            "instructions": "Has the stated goal already been verified as achieved by the observations?",
        },
        "needs_user": {
            "type": "noul",
            "instructions": (
                "Is progress blocked on a decision, permission, or missing information "
                "that only the user can provide?"
            ),
        },
        "next_step": {
            "type": "choice",
            "instructions": "What should the agent do next?",
            "criteria": {
                "continue": "Keep going with the current approach; observations show progress.",
                "adjust": "Change approach because the current one is not working.",
                "ask_user": "Stop and ask the user for a decision or missing information.",
                "finish": "The goal is achieved or nothing useful remains to do.",
            },
        },
    },
    "relevance": {
        "relevant": {
            "type": "noul",
            "instructions": "Does the item directly help answer or act on the goal?",
        },
        "fit": {
            "type": "score",
            "instructions": "How well does the item fit the goal?",
            "criteria": [
                "Irrelevant or contradicts the goal.",
                "Adjacent or only partly useful.",
                "Directly useful, but incomplete.",
                "Directly answers or advances the goal.",
            ],
        },
    },
}
