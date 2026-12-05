#!/usr/bin/env python3
"""From github.com/xoadev/xoa-base (infra/plan_destroys.py): change it here.

Exits 1, listing them, when the OpenTofu plan on standard input (`tofu show -json`) destroys or replaces anything:
`make infra-apply` stops there for a person to read it.

>>> plan = {"resource_changes": [{"address": "a", "change": {"actions": ["update"]}},
...                              {"address": "b", "change": {"actions": ["delete", "create"]}},
...                              {"address": "c", "change": {"actions": ["delete"]}}]}
>>> destroyed(plan)
['b', 'c']
>>> destroyed({})
[]
"""

import json
import sys


def destroyed(plan):
    """The addresses [plan] deletes, alone or to create them again."""
    return [
        c["address"]
        for c in plan.get("resource_changes", [])
        if "delete" in c["change"]["actions"]
    ]


if __name__ == "__main__":
    addresses = destroyed(json.load(sys.stdin))
    for address in addresses:
        print(f"destroys or replaces {address}", file=sys.stderr)
    sys.exit(1 if addresses else 0)
