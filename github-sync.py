#!/usr/bin/env python3
"""github-sync: Sync high-scoring ideas from idea-capture to GitHub Issues.

Reads the idea-capture index and auto-creates GitHub Issues for ideas that
meet a score threshold. No external dependencies (stdlib + urllib only).

Usage:
    python3 github-sync.py --token <PAT> --owner <owner> --repo <repo> [--threshold N] [--dry-run]
    python3 github-sync.py --config /path/to/config.json

Config file (JSON):
    {
      "token": "ghp_...",
      "owner": "kiko-cloudy",
      "repo": "idea-capture",
      "threshold": 3,
      "root": "~/.idea-capture"
    }
"""

import argparse
import json
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

API_BASE = "https://api.github.com"
DEFAULT_THRESHOLD = 3  # minimum score to auto-open an issue
DEFAULT_ROOT = Path.home() / ".idea-capture"


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def score_idea(idea: dict) -> int:
    """Score an idea for issue-worthiness.

    Heuristic: count distinct tags + related ideas + length bonus.
    Higher score = more "important" idea.
    """
    score = 0
    # Tags: each tag adds 1 (manual curation signal)
    tags = idea.get("tags", [])
    score += len(tags)
    # Related ideas: each link adds 1 (cross-reference signal)
    related = idea.get("related", [])
    score += len(related)
    # Length bonus: ideas with longer text get +1 (non-trivial)
    text = idea.get("text", "")
    if len(text) > 80:
        score += 1
    if len(text) > 200:
        score += 1
    # Category bonus: "product" and "ai" are more actionable
    cat = idea.get("auto_category", "other")
    if cat in ("product", "ai"):
        score += 1
    return score


# ---------------------------------------------------------------------------
# GitHub API (stdlib-only)
# ---------------------------------------------------------------------------

def gh_get(url: str, token: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"token {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def gh_post(url: str, payload: dict, token: str) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"token {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def gh_patch(url: str, payload: dict, token: str) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"token {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
        },
        method="PATCH",
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def fetch_open_issues(owner: str, repo: str, token: str) -> list[dict]:
    """Fetch all open issues (paginated)."""
    issues = []
    page = 1
    while True:
        url = f"{API_BASE}/repos/{owner}/{repo}/issues?state=open&per_page=100&page={page}"
        data = gh_get(url, token)
        # Filter out PRs
        data = [i for i in data if "pull_request" not in i]
        issues.extend(data)
        if len(data) < 100:
            break
        page += 1
    return issues


def check_issue_exists(issues: list[dict], idea: dict, score: int) -> Optional[dict]:
    """Check if an issue already exists for this idea.

    Match by: idea id in the issue body, OR exact title match.
    """
    idea_id = idea["id"]
    title_prefix = f"[idea:{idea_id}]"
    for issue in issues:
        if title_prefix in (issue.get("title") or ""):
            return issue
    return None


def create_issue(owner: str, repo: str, idea: dict, score: int, token: str) -> dict:
    """Create a GitHub Issue for the idea."""
    idea_id = idea["id"]
    text = idea.get("text", "")
    tags = idea.get("tags", [])
    cat = idea.get("auto_category", "other")
    related = idea.get("related", [])
    created = idea.get("created_at", "")

    title = f"[idea:{idea_id}] {text[:60]}"
    if len(text) > 60:
        title += "…"

    body_lines = [
        text,
        "",
        f"**Idea ID:** `{idea_id}`",
        f"**Score:** {score}",
        f"**Category:** {cat}",
        f"**Created:** {created}",
    ]
    if tags:
        body_lines.append(f"**Tags:** {', '.join(tags)}")
    if related:
        body_lines.append(f"**Related:** {', '.join(related)}")
    body_lines.append("")
    body_lines.append("_Auto-synced by idea-capture github-sync._")

    payload = {
        "title": title,
        "body": "\n".join(body_lines),
        "labels": [cat],
    }
    url = f"{API_BASE}/repos/{owner}/{repo}/issues"
    return gh_post(url, payload, token)


def ensure_labels(owner: str, repo: str, token: str, cats: list[str]) -> None:
    """Ensure labels exist for the given categories."""
    try:
        existing = gh_get(f"{API_BASE}/repos/{owner}/{repo}/labels?per_page=100", token)
        existing_names = {l["name"].lower() for l in existing}
        for cat in cats:
            if cat.lower() not in existing_names:
                gh_post(
                    f"{API_BASE}/repos/{owner}/{repo}/labels",
                    {"name": cat, "color": "d0d0d0"},
                    token,
                )
                print(f"  created label: {cat}")
    except (urllib.error.HTTPError, json.JSONDecodeError) as e:
        print(f"  warning: could not ensure labels ({e})", file=sys.stderr)


# ---------------------------------------------------------------------------
# Main sync logic
# ---------------------------------------------------------------------------

def load_ideas(root: Path) -> dict[str, dict]:
    """Load idea index from idea-capture root."""
    idx = root / "ideas.json"
    if idx.exists():
        return json.loads(idx.read_text())
    # Fallback: scan jsonl
    jsonl = root / "ideas.jsonl"
    ideas = {}
    if jsonl.exists():
        for line in jsonl.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                ideas[d["id"]] = d
    return ideas


def sync(
    owner: str,
    repo: str,
    token: str,
    threshold: int,
    dry_run: bool,
    root: Optional[Path] = None,
) -> None:
    root = root or DEFAULT_ROOT
    print(f"Loading ideas from {root} …")
    ideas = load_ideas(root)
    if not ideas:
        print("No ideas found. Nothing to sync.")
        return

    print(f"Found {len(ideas)} ideas.")
    # Score all
    scored = [(score_idea(i), iid, i) for iid, i in ideas.items()]
    scored.sort(key=lambda x: -x[0])
    above = [(s, iid, i) for s, iid, i in scored if s >= threshold]
    print(f"{len(above)} ideas at or above threshold {threshold}.")

    if not above:
        print("No ideas meet the threshold.")
        return

    # Check existing issues
    print(f"Fetching open issues from {owner}/{repo} …")
    existing = fetch_open_issues(owner, repo, token)
    print(f"  {len(existing)} open issues.")

    # Ensure labels
    cats = sorted({i.get("auto_category", "other") for _, _, i in above})
    if not dry_run:
        ensure_labels(owner, repo, token, cats)

    created = 0
    skipped = 0
    for score, iid, idea in above:
        existing_issue = check_issue_exists(existing, idea, score)
        if existing_issue:
            print(f"  skip  {iid} ({score} pts) — issue #{existing_issue['number']} already open")
            skipped += 1
            continue
        if dry_run:
            print(f"  [dry-run] would create issue for {iid} ({score} pts): {idea.get('text', '')[:50]}")
            continue
        try:
            issue = create_issue(owner, repo, idea, score, token)
            print(f"  created #{issue['number']} ({score} pts): {issue['title'][:50]}")
            created += 1
            time.sleep(0.5)  # be gentle
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:200]
            print(f"  error  {iid} ({score} pts): HTTP {e.code} — {body}", file=sys.stderr)
            skipped += 1

    print(f"\nDone: {created} created, {skipped} skipped, {len(above)} total.")
    if dry_run:
        print("(dry-run — no changes made)")


def main():
    parser = argparse.ArgumentParser(
        description="Sync high-scoring ideas from idea-capture to GitHub Issues"
    )
    parser.add_argument("--token", help="GitHub PAT (or use config file)")
    parser.add_argument("--owner", help="GitHub owner (or use config file)")
    parser.add_argument("--repo", help="GitHub repo (or use config file)")
    parser.add_argument(
        "--threshold",
        type=int,
        default=None,
        help=f"Score threshold (default: {DEFAULT_THRESHOLD})",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview without creating issues"
    )
    parser.add_argument(
        "--config", help="Path to config JSON file"
    )
    parser.add_argument(
        "--root",
        help="Idea-capture storage root (default: ~/.idea-capture)",
    )
    args = parser.parse_args()

    # Load config
    token = args.token
    owner = args.owner
    repo = args.repo
    threshold = args.threshold or DEFAULT_THRESHOLD
    root_str = args.root

    if args.config:
        cfg = json.loads(Path(args.config).expanduser().read_text())
        token = token or cfg.get("token")
        owner = owner or cfg.get("owner")
        repo = repo or cfg.get("repo")
        threshold = threshold if args.threshold else cfg.get("threshold", DEFAULT_THRESHOLD)
        root_str = root_str or cfg.get("root")

    # Fallback: read token from ~/.git-credentials
    if not token:
        creds = Path.home() / ".git-credentials"
        if creds.exists():
            line = creds.read_text().strip()
            parsed = urllib.parse.urlparse(line)
            token = parsed.password
            print(f"Loaded token from {creds}", file=sys.stderr)

    if not owner or not repo:
        print("Error: --owner and --repo required (or use --config)", file=sys.stderr)
        sys.exit(1)
    if not token:
        print("Error: --token required (or use --config or ~/.git-credentials)", file=sys.stderr)
        sys.exit(1)

    root = Path(root_str).expanduser() if root_str else None
    sync(
        owner=owner,
        repo=repo,
        token=token,
        threshold=threshold,
        dry_run=args.dry_run,
        root=root,
    )


if __name__ == "__main__":
    main()
