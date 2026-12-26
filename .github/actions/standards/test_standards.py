"""Run with python -I test_standards.py in the standards action's venv."""
import contextlib
import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standards as policy
from commits import commits

TODAY = dt.date(2026, 12, 20)
SHA = "a" * 40
HEAD = "b" * 40


class Standards(unittest.TestCase):
    def test_change_ranges(self):
        for length in (40, 64):
            base, head = "a" * length, "b" * length
            pr = {"pull_request": {"base": {"sha": base}, "head": {"sha": head}}}
            self.assertEqual(commits(pr, "f" * length), f"{base}..{head}")
            self.assertEqual(commits({"before": base}, head), f"{base}..{head}")
            self.assertEqual(commits({}, head), "-1 " + head)
            self.assertEqual(commits({"created": True, "before": "0" * length}, head), head)
        for base, head in [("--all", HEAD), (SHA, "b" * 64), ("0" * 64, HEAD),
                           (SHA, "a" * 39), (SHA, "b" * 41), (SHA, "x" * 40)]:
            with self.assertRaises(ValueError):
                commits({"before": base}, head)

    def test_package_cache(self):
        def errors(action, **args):
            return list(policy.step_problems([{"uses": action + "@" + SHA, "with": args}]))
        self.assertTrue(errors("actions/setup-node", cache="pnpm"))
        self.assertTrue(errors("pnpm/action-setup", cache=True))
        self.assertTrue(errors("actions/cache/restore", path="abc\n~/.pnpm-store"))
        self.assertFalse(errors("actions/cache", path="node_modules/.astro", key="pnpm-lock"))
        self.assertFalse(errors("pnpm/action-setup", cache=False))

    def test_workflows_and_composites(self):
        job = {"runs-on": "ubuntu-latest", "steps": [{"uses": "actions/checkout@v7"}]}
        invalid = {"jobs": {"build": job}}
        self.assertEqual(len(list(policy.workflow_problems(invalid))), 4)
        self.assertEqual(len(list(policy.workflow_problems({"runs": job}))), 2)
        valid = {"permissions": {}, "jobs": {"lint": {"uses": "$/.github/workflows/lint.yml"}}}
        self.assertFalse(list(policy.workflow_problems(valid)))

    def test_actionlint_adapter(self):
        src = ("on: push\nconcurrency:\n  group: deploy\n  queue: max\njobs:\n"
               "  test:\n    uses: $/.github/workflows/test.yml\n")
        out = policy.lint_text(src)
        self.assertEqual(out, src.replace("  queue: max", "").replace("$/", "./"))
        other = src.replace("queue: max", "queue: wrong")
        self.assertIn("queue: wrong", policy.lint_text(other))
        with self.assertRaises(ValueError):
            policy.lint_text(src.replace("  queue:", "  cancel-in-progress: true\n  queue:"))

    def test_release_age(self):
        base = "minimumReleaseAge: 10080\n"
        valid = base + "minimumReleaseAgeExclude:\n  # published 2026-12-14: urgent fix\n  - '@org/lib@2.1.0'\n"
        self.assertFalse(list(policy.age_problems(base, TODAY)))
        self.assertFalse(list(policy.age_problems(valid, TODAY)))
        for broken in (base.replace("10080", "1440"), base + "trustLockfile: true",
                       base + "minimumReleaseAgeStrict: false", valid.replace("2.1.0", "*"),
                       valid.replace("12-14", "12-13"), valid.replace("published", "released")):
            with self.subTest(broken=broken):
                self.assertTrue(list(policy.age_problems(broken, TODAY)))

    def test_node_and_biome(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "pnpm-lock.yaml").write_text("---\n")
            (root / ".node-version").write_text("26\n")
            (root / "pnpm-workspace.yaml").write_text("minimumReleaseAge: 10080\n")
            (root / "biome.json").write_text('{"extends": ["@example/biome-config/base"]}')
            scripts = dict.fromkeys(["lint", "verify", "typecheck", "test", "fix"], "other")
            scripts["lint"] = "biome check --error-on-warnings . && node check.mjs"
            pkg = {"packageManager": "pnpm@12.30.1", "scripts": scripts,
                   "devDependencies": {"@example/biome-config": "github:owner/config#semver:^2.0.0"}}
            self.assertFalse(list(policy.node_problems(root, pkg, TODAY)))
            scripts["lint"] = "biome check ."
            pkg["packageManager"] = "pnpm@12"
            (root / ".node-version").write_text("24\n")
            self.assertEqual({k for k, _ in policy.node_problems(root, pkg, TODAY)}, {"pnpm", "node", "biome"})

    def test_exceptions_expire_and_cannot_skip_workflow_safety(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(temp)
            workflows = root / ".github/workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text("permissions: {}\njobs:\n  ci:\n    uses: $/.github/workflows/lint.yml\n")
            (root / "renovate.json").write_text('{"extends": ["github>Test/renovate"]}')
            (root / "lefthook.yml").write_text("assert_lefthook_installed: true\n")
            self.assertTrue(policy.enforce(root, "test", TODAY))
            waiver = {"owner": "team", "reason": "migrate", "created": "2026-12-19", "expires": "2026-12-22"}
            path = root / ".github/standards-exceptions.json"
            path.write_text(json.dumps({"worktrees": waiver}))
            self.assertFalse(policy.enforce(root, "test", TODAY))
            with self.assertRaises(ValueError):
                policy.enforce(root, "test", TODAY + dt.timedelta(days=2))
            path.write_text(json.dumps({"workflow": waiver}))
            with self.assertRaises(ValueError):
                policy.enforce(root, "test", TODAY)


if __name__ == "__main__":
    unittest.main()
