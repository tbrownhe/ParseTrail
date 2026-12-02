"""Keep internal set identity in history while presenting the user's note."""

import re


def user_review_note(reason: str) -> str:
    reason = re.sub(
        r"\n\[Selected authorization [0-9a-f]{64}\]\n\[Resolution (?:set|change) [0-9a-f]{64}\]$", "", reason
    )
    return re.sub(r"\n\[(?:Ordinary review|Review|Resolution|Occurrence) set [0-9a-f]{64}\]$", "", reason)
