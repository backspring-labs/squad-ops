#!/usr/bin/env python3
"""A Campaign's proposals approved on the first pass, with every lesson that would contaminate
the figure left out and named (SIP-0110 §0.11 "The cases", #3297; the 2.10 plan's item 12).

    python scripts/dev/campaign_first_pass.py <campaign-id> [--json]

The certification's pre-registration names this command, so the figure is read the same way by
whoever runs it. It prints:
- **the figure:** proposals approved at their first ruling, over ``n`` counted;
- **the all-in count** beside it: every proposal, contaminated ones included. It's never the
  claim; it shows how far the exclusions moved the figure;
- **each proposal left out,** with its lesson and the reason (``squadops.campaigns.first_pass``).

Whether ``n`` after the exclusions is large enough to read is the pre-registration's to say,
before the run, and never this script's.

It reads, and writes nothing. It talks to the runtime API with the CLI's own client and token
(``squadops login`` first). Exit 0 with a figure, and 2 when a read fails or the Campaign has no
ruled proposal, since reading nothing isn't a figure.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from typing import Any

from squadops.campaigns.first_pass import (
    FirstPass,
    first_pass,
    items_by_cycle,
    items_by_run,
    lesson_items,
)

Get = Callable[..., Any]

#: A page's size, the API's largest. A full page means there may be more.
PAGE = 500


def every_page(get: Get, path: str, **params: Any) -> list[dict]:
    items: list[dict] = []
    while True:
        page = get(path, params={**params, "limit": PAGE, "offset": len(items)})
        items.extend(page)
        if len(page) < PAGE:
            return items


def read(get: Get, campaign_id: str) -> FirstPass:
    """The Campaign's figure, from its ledger, its proposal runs' exposures, the project's
    lessons and observations, and every one of the project's Campaign ledgers (an observation or
    a replay case may come from another Campaign of the same goal set)."""
    campaign = get(f"/api/v1/campaigns/{campaign_id}")
    project_id = campaign["project_id"]
    ledger = get(f"/api/v1/campaigns/{campaign_id}/ledger")
    ledgers = [
        ledger
        if c["campaign_id"] == campaign_id
        else get(f"/api/v1/campaigns/{c['campaign_id']}/ledger")
        for c in every_page(get, "/api/v1/campaigns", project_id=project_id)
    ]
    memory = f"/api/v1/projects/{project_id}"
    items = lesson_items(
        get(f"{memory}/lessons"),
        get(f"{memory}/observations"),
        items_by_cycle(ledgers),
        items_by_run(ledgers),
    )
    runs = {e["run_id"] for e in ledger if e.get("ruling")}
    exposures = {run: get(f"{memory}/exposures", params={"run_id": run}) for run in sorted(runs)}
    return first_pass(campaign_id, ledger, exposures, items)


def render(figure: FirstPass) -> str:
    lines = [
        f"{figure.campaign_id}: {figure.approved} of {figure.ruled} approved on the first pass",
        f"  all-in, never the claim: {figure.all_in_approved} of {figure.all_in_ruled}",
    ]
    for left in figure.left_out:
        lines.append(
            f"  left out: {left.proposal_id} (item {left.backlog_item or 'none'}, run "
            f"{left.run_id}): {left.revision_id}, {left.reason.value}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, get: Get | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("campaign_id")
    parser.add_argument("--json", action="store_true", help="print the record as JSON")
    args = parser.parse_args(argv)
    if get is None:
        from squadops.cli.client import get_client

        get = get_client().get
    try:
        figure = read(get, args.campaign_id)
    except Exception as e:  # noqa: BLE001 - a read that fails is the answer, named
        print(f"campaign_first_pass: a read failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if figure.all_in_ruled == 0:
        print(
            f"campaign_first_pass: {args.campaign_id} has no ruled proposal to read",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(figure.to_dict(), indent=2) if args.json else render(figure))
    return 0


if __name__ == "__main__":
    sys.exit(main())
