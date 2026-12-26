"""Read-only checks for a checkout. Never import or execute the project's own code."""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

# YAML 1.1 would read workflow keys "on" and "off" as booleans.
class Loader(yaml.SafeLoader):
    pass


Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if not tag.endswith(":bool")]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile("^(true|false)$", re.I), list("tTfF"))


def read(path):
    if path.is_symlink():
        raise ValueError("symlinks are not configuration")
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def config(path):
    return yaml.load(read(path), Loader=Loader) or {}


def age_problems(text, today):
    cfg = yaml.load(text, Loader=Loader) or {}
    if cfg.get("minimumReleaseAge") != 10080:
        yield "set minimumReleaseAge to 10080"
    if cfg.get("minimumReleaseAgeStrict", True) is not True or cfg.get("trustLockfile", False) is not False:
        yield "keep strict age checks and verify every lockfile entry"
    exceptions = cfg.get("minimumReleaseAgeExclude", [])
    if not isinstance(exceptions, list):
        yield "minimumReleaseAgeExclude must be a list of exact versions"
        return
    for entry in exceptions:
        if not isinstance(entry, str) or not re.fullmatch(r"(?:@[\w.-]+/)?[\w.-]+@\d+\.\d+\.\d+(?:-[\w.-]+)?", entry):
            yield "release-age exception needs an exact package version"
            continue
        # Require the reason and published date on the immediately preceding line.
        match = re.search(r"^[ \t]*#[ \t]+published (\d{4}-\d\d-\d\d): \S[^\n]*\n[ \t]*- +['\"]?"
                          + re.escape(entry) + r"['\"]?[ \t]*$", text, re.M)
        if not match or not 0 <= (today - dt.date.fromisoformat(match[1])).days < 7:
            yield "remove stale exception or add '# published YYYY-MM-DD: reason' directly above it"


def node_problems(root, package, today):
    pin = package.get("packageManager", "")
    if not re.fullmatch(r"pnpm@12\.\d+\.\d+(?:\+sha\d+\.[a-f0-9]+)?", pin):
        yield "pnpm", "pin pnpm 12 exactly in packageManager"
    if not (root / "pnpm-lock.yaml").is_file():
        yield "pnpm", "commit pnpm-lock.yaml"
    for issue in age_problems(read(root / "pnpm-workspace.yaml"), today):
        yield "release-age", issue
    version = read(root / ".node-version").strip()
    if not re.fullmatch(r"26(?:\.\d+\.\d+)?", version):
        yield "node", "select Node 26 in .node-version"
    scripts = package.get("scripts", {})
    if not scripts:  # Dependency-only manifests pin tools without an application.
        return
    required = {"verify", "lint", "typecheck", "test", "fix"}
    if missing := required.difference(scripts):
        yield "scripts", "missing " + ", ".join(sorted(missing))
    lint = scripts.get("lint", "")
    if not re.search(r"(?:^|&&\s*)(?:pnpm (?:exec )?)?biome (?:check|ci) [^&|]*--error-on-warnings(?:\s|$)", lint):
        yield "biome", "run biome check --error-on-warnings in lint"
    biome = read(root / "biome.json") or read(root / "biome.jsonc")
    if "/biome-config/base" in biome:
        sources = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
        if not any(key.endswith("/biome-config") and re.search(r"#semver:\^2\.", ref) for key, ref in sources.items()):
            yield "biome", "extend the v2 base from a compatible git release"
    elif not all(f'"{key}"' in biome for key in ("noUndeclaredDependencies", "noSecrets",
                         "noFocusedTests", "noSkippedTests", "noFloatingPromises", "noMisusedPromises")):
        yield "biome", "use the shared base or its public standalone equivalent"


def step_problems(items):
    for step in items:
        uses = step.get("uses", "")
        if not uses or uses.startswith(("./", "$/")):
            continue
        name, _, pin = uses.partition("@")
        if not re.fullmatch("[a-f0-9]{40}", pin):
            yield "pin every external action or reusable workflow to a full commit"
        args = step.get("with", {})
        if name == "actions/checkout" and args.get("persist-credentials") is not False:
            yield "set persist-credentials: false on checkout"
        if name == "actions/setup-node" and args.get("package-manager-cache") is not False:
            yield "set package-manager-cache: false explicitly"
        if name in ("actions/setup-node", "pnpm/action-setup") and args.get("cache", False) not in (False, "false", ""):
            yield "do not cache package stores"
        if name in ("actions/cache", "actions/cache/save", "actions/cache/restore") and "pnpm" in str(args.get("path", "")).lower():
            yield "do not cache the pnpm store"
        if name == "1password/install-cli-action" and not re.fullmatch(r"\d+\.\d+\.\d+", str(args.get("version", ""))):
            yield "pin the 1Password CLI version"


def workflow_problems(doc):
    if "runs" in doc:
        yield from step_problems(doc["runs"].get("steps", []))
        return
    if doc.get("permissions") != {}:
        yield "start with permissions: {} and grant permissions per job"
    if not doc.get("jobs"):
        yield "expected workflow jobs"
    for job in doc.get("jobs", {}).values():
        if "runs-on" in job and not job.get("timeout-minutes"):
            yield "set an explicit timeout on each runner job"
        yield from step_problems([job, *job.get("steps", [])])


def manifests(root):
    for pattern in ("workflows/*.y*ml", "actions/**/action.y*ml"):
        for file in sorted((root / ".github").glob(pattern)):
            if file.suffix in (".yml", ".yaml"):
                yield file


def lint_text(text):
    # GitHub accepts concurrency.queue but actionlint 1.7.12 predates it.
    # Only hide the exact queue: max entry on a concurrency mapping.
    lines = text.splitlines(keepends=True)
    ast = yaml.compose(text, Loader=Loader)
    for parent in [ast, *(job for key, jobs in ast.value if key.value == "jobs" for _, job in jobs.value)]:
        for key, group in parent.value:
            if key.value != "concurrency" or not isinstance(group, yaml.MappingNode):
                continue
            values = {k.value: v for k, v in group.value}
            if "queue" not in values or values["queue"].value != "max":
                continue
            if "cancel-in-progress" in values and values["cancel-in-progress"].value != "false":
                raise ValueError("queue: max is incompatible with cancellation")
            row = values["queue"].start_mark.line
            if re.fullmatch(r"\s*queue:\s*max\s*(?:#.*)?\n?", lines[row]):
                lines[row] = "\n"
    return re.sub(r"""^(\s*(?:- +)?uses:\s*['"]?)\$/""", r"\1./", "".join(lines), flags=re.M)


def actionlint(root, executable):
    # actionlint 1.7.12 predates GitHub's $/ same-revision syntax. Translate
    # uses keys only, in temporary copies, retaining line numbers and inputs.
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        (tmp / ".git").mkdir()
        for path in manifests(root):
            target = tmp / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(lint_text(read(path)))
        config_file = next((root / ".github" / f"actionlint.{ext}" for ext in ("yaml", "yml")
                            if (root / ".github" / f"actionlint.{ext}").exists()), None)
        settings = config(config_file) if config_file else {}
        settings.setdefault("self-hosted-runner", {}).setdefault("labels", []).append("ubuntu-26.04")
        (tmp / ".github/actionlint.yaml").write_text(yaml.safe_dump(settings))
        return subprocess.run([executable, "-shellcheck=", "-pyflakes=", "-oneline"], cwd=tmp).returncode


def problems(root, owner, today):
    ignore = read(root / ".gitignore")
    for pattern in (".worktrees", ".claude/worktrees"):
        if not re.search(r"^/?" + re.escape(pattern) + r"/?(?:\*\*)?$", ignore, re.M):
            yield "worktrees", f"ignore {pattern}/ in .gitignore"
    for hook in ("lefthook.yml", "lefthook.yaml"):
        if (root / hook).exists() and config(root / hook).get("assert_lefthook_installed") is not True:
            yield "hooks", "set assert_lefthook_installed: true"
    for file in root.glob(".env*"):
        if file.name.endswith((".example", ".sample", ".template")) or not file.is_file():
            continue
        for line in read(file).splitlines():
            if line.lstrip().startswith("#"):
                continue
            for ref in re.findall(r"op://[^\s'\"]+", line):
                if not re.match("op://[a-z2-7]{26}/[a-z2-7]{26}/.", ref):
                    yield "references", "use vault and item IDs in committed environment references"
    renovate = json.loads(read(root / "renovate.json") or "{}")
    bases = [item.lower() for item in renovate.get("extends", [])]
    if f"github>{owner.lower()}/renovate" not in bases:
        # Public repos may need a standalone preset.
        if not ("config:recommended" in bases and renovate.get("minimumReleaseAge") == "7 days"
                and any(r.get("pinDigests") and "github-actions" in r.get("matchManagers", [])
                        for r in renovate.get("packageRules", []))):
            yield "renovate", "extend the owner's preset or keep the standalone age and action-pin rules"
    package = json.loads(read(root / "package.json") or "{}")
    if "packageManager" in package or package.get("scripts") or (root / "pnpm-lock.yaml").exists():
        yield from node_problems(root, package, today)
    files = list(manifests(root))
    if not any(file.parent.name == "workflows" for file in files):
        yield "workflow", "no workflows found"
    for file in files:
        for problem in workflow_problems(config(file)):
            yield "workflow", f"{file.name}: {problem}"


def enforce(root, owner, today):
    findings = list(problems(root, owner, today))
    waivers = json.loads(read(root / ".github/standards-exceptions.json") or "{}")
    for key, item in waivers.items():
        # Only migration rules can be waived. Reject stale and unused waivers.
        if key not in {"scripts", "biome", "node", "hooks", "worktrees"} or not any(k == key for k, _ in findings):
            raise ValueError("invalid or unused exception")
        start, end = map(dt.date.fromisoformat, (item["created"], item["expires"]))
        if not (start <= today < end and (end - start).days <= 30
                and item["owner"].strip() and item["reason"].strip()):
            raise ValueError("invalid or expired exception")
        print(f"WARNING: temporary {key} exception expires {end}")
    errors = [(k, v) for k, v in findings if k not in waivers]
    for key, detail in errors:
        print(f"ERROR [{key}] {detail}")
    return bool(errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default=os.environ.get("GITHUB_REPOSITORY_OWNER"))
    parser.add_argument("--actionlint", default="actionlint")
    args = parser.parse_args()
    if not args.owner:
        parser.error("--owner required outside GitHub Actions")
    root = Path.cwd()
    try:
        rejected = enforce(root, args.owner, dt.datetime.now(dt.timezone.utc).date())
        lint_status = actionlint(root, args.actionlint)
    except (OSError, KeyError, TypeError, AttributeError, ValueError, yaml.YAMLError) as exc:
        # YAML exceptions can quote input lines, including credentials.
        sys.exit(f"Invalid configuration ({type(exc).__name__}). Check syntax, exception scope, dates and expiry.")
    sys.exit(1 if rejected or lint_status else 0)
