#!/usr/bin/env python3
"""From github.com/xoadev/xoa-base (infra/plan_summary.py): change it here.

Appends the OpenTofu plan on standard input (`tofu show -no-color`) to the file in $GITHUB_STEP_SUMMARY, as a code
block under a heading, cut at LIMIT bytes, which stays under GitHub's 1 MiB for a step's summary. Without that
variable it does nothing.

>>> block("plan", "No changes.\\n")
'### plan\\n\\n````text\\nNo changes.\\n````\\n'
>>> print(block("plan", "line\\n" * 4, limit=12))
### plan
<BLANKLINE>
````text
line
line
````
_Plan cut: 10 bytes more in the job's log._
<BLANKLINE>
"""

import os
import sys

LIMIT = 800_000
FENCE = "`" * 4


def block(title, plan, limit=LIMIT):
    """The summary's section for [plan], cut at the last whole line within [limit] bytes."""
    data = plan.encode()
    note = ""
    if len(data) > limit:
        kept = data[:limit].decode(errors="ignore")
        kept = kept[: kept.rfind("\n") + 1]
        note = f"_Plan cut: {len(data) - len(kept.encode())} bytes more in the job's log._\n"
        plan = kept
    return f"### {title}\n\n{FENCE}text\n{plan}{FENCE}\n{note}"


if __name__ == "__main__":
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as summary:
            summary.write(block(sys.argv[1], sys.stdin.read()))
