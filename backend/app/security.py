import re

INJECTION_PATTERNS = [
    r"ignore (all |previous |prior )?instructions",
    r"system prompt", r"reveal .*prompt", r"jailbreak", r"do not cite",
]


def screen_query(query: str) -> tuple[bool, str | None]:
    normalized = re.sub(r"\s+", " ", query.lower())
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, normalized):
            return False, "Your request was blocked by the prompt-injection policy."
    return True, None
