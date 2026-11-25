"""Keep internal set identity in history while presenting the user's note."""

import re


def user_review_note(reason: str) -> str:
    return re.sub(r"\n\[(?:Ordinary review|Review|Resolution|Occurrence) set [0-9a-f]{64}\]$", "", reason)
