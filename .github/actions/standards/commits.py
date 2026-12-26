"""Gitleaks log options, restricted to immutable SHAs from the event."""
import json
import os
import re
from pathlib import Path


def commits(event, sha):
    pr = event.get("pull_request")
    if pr:
        # Exclude upstream changes even when the PR has merged main.
        base, head = pr["base"]["sha"], pr["head"]["sha"]
    else:
        base, head = event.get("before"), sha
    if not re.fullmatch("[a-f0-9]{40}", head):
        raise ValueError("invalid event head")
    if base and base != "0" * 40:
        if not re.fullmatch("[a-f0-9]{40}", base):
            raise ValueError("invalid event base")
        return f"{base}..{head}"
    if event.get("created"):
        return head  # A new branch may have several commits and no prior ref.
    return f"-1 {head}"  # workflow_dispatch and scheduled audits


if __name__ == "__main__":
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    print(commits(payload, os.environ["GITHUB_SHA"]))
