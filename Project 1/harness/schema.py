"""The fixed JSON schemas. The models are called with strict structured output
(OpenAI `json_schema`, strict=True), so the harness never parses free text.

Field order matters for the judge: the reason comes first so the model writes its
reasoning before it commits to a verdict.
"""

EXPLANATION = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "steps", "output", "caveats"],
    "properties": {
        "summary": {"type": "string", "description": "One or two sentences: what question this query answers."},
        "steps": {"type": "array", "items": {"type": "string"},
                  "description": "Plain-language steps, in the order that matters for the result."},
        "output": {"type": "string", "description": "What one row of the result is and what each column means."},
        "caveats": {"type": "array", "items": {"type": "string"},
                    "description": "Subtle points that change the answer (ties, records with no match, integer division...). Empty if none."},
    },
}

FAILURE_TYPES = ["none", "incorrect", "incomplete", "hallucinated", "unclear"]

JUDGE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reason", "failure_type", "score", "verdict"],
    "properties": {
        "reason": {"type": "string", "description": "At most 2 sentences, naming the specific problem or why it passes."},
        "failure_type": {"type": "string", "enum": FAILURE_TYPES},
        "score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
    },
}

PAIRWISE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reason", "winner"],
    "properties": {
        "reason": {"type": "string"},
        "winner": {"type": "string", "enum": ["A", "B", "tie"]},
    },
}

# Dataset building only: one targeted error injected into a good explanation.
DEFECTS = ["incorrect", "incomplete", "hallucinated", "unclear"]
PERTURBED = {
    "type": "object",
    "additionalProperties": False,
    "required": ["explanation", "change"],
    "properties": {
        "explanation": EXPLANATION,
        "change": {"type": "string", "description": "What was changed and why it makes the explanation wrong."},
    },
}


def validate_judge(obj):
    """Belt and braces: strict mode already enforces this, but a judge row must never be malformed."""
    if not isinstance(obj, dict):
        return "not an object"
    if obj.get("verdict") not in ("pass", "fail"):
        return "bad verdict"
    if obj.get("score") not in (1, 2, 3, 4, 5):
        return "bad score"
    if obj.get("failure_type") not in FAILURE_TYPES:
        return "bad failure_type"
    return None
