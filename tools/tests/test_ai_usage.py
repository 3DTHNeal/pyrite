"""The AI usage review (epic #497): evidence of how the candidate uses AI, counted by code from what they name (#492),
reviewed by Claude with every line held to that evidence (#493), and kept as the AI's own file, sealed, which the
candidate can hide lines of but never edit (#494)."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import unittest
import unittest.mock as mock
from pathlib import Path

import support
from support import CFG

from pyrite import aiusage, cli, store

# What the candidate typed in each session. None of it may reach the evidence, the prompt or the review.
TYPED = "SECRET-PROMPT-TEXT"


def _user(text, at, **extra):
    return json.dumps({"type": "user", "timestamp": at, "message": {"role": "user", "content": text}, **extra})


def write_transcripts(folder: Path) -> None:
    """Two projects of Claude Code transcripts, as it keeps them: three sessions with prompts typed, and one with none."""
    one, two = folder / "-home-alex-rig", folder / "-home-alex-site"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    (one / "a.jsonl").write_text("\n".join([
        _user(f"{TYPED} plan the bench tests", "2026-10-01T09:00:00Z"),
        json.dumps({"type": "assistant", "timestamp": "2026-10-01T09:00:05Z", "message": {"content": "Sure."}}),
        _user(f"{TYPED} now write them", "2026-10-01T09:10:00Z"),
        _user("<system-reminder>A reminder the app wrote.</system-reminder>", "2026-10-01T09:11:00Z"),
        _user(f"{TYPED} a sub-agent's prompt", "2026-10-01T09:12:00Z", isSidechain=True),
        "not json at all",
    ]) + "\n", encoding="utf-8")
    (one / "b.jsonl").write_text(_user(f"{TYPED} review the diff", "2026-11-02T10:00:00Z") + "\n", encoding="utf-8")
    (two / "c.jsonl").write_text("\n".join([
        _user(f"{TYPED} fix the page", "2026-11-20T15:00:00Z"),
        _user(f"{TYPED} and the footer", "2026-11-20T15:30:00Z"),
    ]) + "\n", encoding="utf-8")
    (two / "d.jsonl").write_text(json.dumps({"type": "summary", "summary": "nothing typed"}) + "\n", encoding="utf-8")


def git(repo: Path, *args: str, when: str = "", email: str = "alex@example.com") -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Alex Rivera", "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": "Alex Rivera",
           "GIT_COMMITTER_EMAIL": email, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(repo.parent)}
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def make_repo(repo: Path) -> None:
    """A repository with four commits: one plain, one with Claude as co-author, one with Copilot, and one by someone
    else with Claude, which isn't the candidate's."""
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "alex@example.com")
    git(repo, "config", "user.name", "Alex Rivera")
    for n, (when, message, email) in enumerate((
            ("2026-03-01T12:00:00+00:00", "Plain change", "alex@example.com"),
            ("2026-04-02T12:00:00+00:00", "With Claude\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>", "alex@example.com"),
            ("2026-05-03T12:00:00+00:00", "With Copilot\n\nco-authored-by: GitHub Copilot <copilot@github.com>", "alex@example.com"),
            ("2026-06-04T12:00:00+00:00", "Someone else\n\nCo-Authored-By: Claude <noreply@anthropic.com>", "sam@example.com"),
    )):
        (repo / f"file{n}.txt").write_text(f"{TYPED} {n}\n", encoding="utf-8")
        git(repo, "add", ".", when=when, email=email)
        git(repo, "commit", "-q", "-m", message, when=when, email=email)


class Workspace(support.Base):
    """A workspace with a copy of the example's profile, and a folder beside it for the candidate's own records."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name) / "workspace"
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        self.records = Path(self.tmp.name) / "records"
        for target in (store, cli):
            patcher = mock.patch.object(target, "ROOT", self.root)
            patcher.start()
            self.addCleanup(patcher.stop)

    def cfg(self, **ai_usage):
        return {**CFG, "ai_usage": ai_usage} if ai_usage else CFG

    def evidence(self) -> str:
        return (self.root / aiusage.FOLDER / aiusage.EVIDENCE).read_text(encoding="utf-8")


class Settings492(unittest.TestCase):
    def test_nothing_is_named_by_default(self):
        self.assertEqual(aiusage.settings({}), {"transcripts": [], "repos": [], "authors": []})
        self.assertEqual(aiusage.problems({}), [])

    def test_each_setting_must_be_a_list_of_text(self):
        self.assertIn("transcripts under [ai_usage]", aiusage.problems({"ai_usage": {"transcripts": "~/.claude/projects"}})[0])
        self.assertIn("repos under [ai_usage]", aiusage.problems({"ai_usage": {"repos": [3]}})[0])
        self.assertIn("[ai_usage]", aiusage.problems({"ai_usage": "yes"})[0])
        self.assertIn("ai_usage", " ".join(store.config_problems({**CFG, "ai_usage": {"repos": "~/code"}})))

    def test_the_example_names_nothing_and_says_how(self):
        text = (store.EXAMPLE_ROOT / "profile" / "search.toml").read_text(encoding="utf-8")
        self.assertIn("[ai_usage]", text)
        self.assertEqual(aiusage.settings(CFG), {"transcripts": [], "repos": [], "authors": []})


class Gather492(Workspace):
    def test_nothing_named_reads_nothing_but_pyrites_own_record(self):
        found = aiusage.gather(self.cfg(), self.conn)
        text = self.evidence()
        self.assertIn("No transcript folders are named", text)
        self.assertIn("No repositories are named", text)
        self.assertIn("## Pyrite's Claude runs", text)
        self.assertEqual(found["figures"], 0)

    def test_transcripts_are_counted_and_no_prompt_is_copied(self):
        write_transcripts(self.records / "projects")
        written = str(self.records / "projects")
        aiusage.gather(self.cfg(transcripts=[written]), self.conn)
        text = self.evidence()
        source = f"(Claude Code transcripts in {written})"
        for line in (f"- Sessions with a prompt typed: 3 {source}", f"- Prompts typed: 5 {source}", f"- Projects: 2 {source}",
                     f"- First prompt: 2026-10-01 {source}", f"- Last prompt: 2026-11-20 {source}"):
            self.assertIn(line, text)
        self.assertNotIn(TYPED, text)
        self.assertNotIn("alex-rig", text)  # A project's folder name is a path on the candidate's computer.

    def test_one_projects_folder_counts_as_one_project(self):
        write_transcripts(self.records / "projects")
        written = str(self.records / "projects" / "-home-alex-rig")
        aiusage.gather(self.cfg(transcripts=[written]), self.conn)
        text = self.evidence()
        self.assertIn(f"- Projects: 1 (Claude Code transcripts in {written})", text)
        self.assertIn(f"- Prompts typed: 3 (Claude Code transcripts in {written})", text)

    def test_two_folders_get_a_total(self):
        write_transcripts(self.records / "projects")
        rig, site = (str(self.records / "projects" / name) for name in ("-home-alex-rig", "-home-alex-site"))
        aiusage.gather(self.cfg(transcripts=[rig, site]), self.conn)
        self.assertIn("- Prompts typed: 5 (Claude Code transcripts, all folders named)", self.evidence())

    def test_a_missing_or_empty_folder_says_what_wasnt_read(self):
        (self.records / "empty").mkdir(parents=True)
        missing, empty = str(self.records / "nowhere"), str(self.records / "empty")
        found = aiusage.gather(self.cfg(transcripts=[missing, empty]), self.conn)
        text = self.evidence()
        self.assertIn(f"- Not read: {missing} doesn't exist.", text)
        self.assertIn(f"- Not read: {empty} has no Claude Code transcripts (.jsonl files).", text)
        self.assertEqual(len(found["not_read"]), 2)

    def test_a_relative_path_is_read_from_the_workspace(self):
        write_transcripts(self.root / "transcripts")
        aiusage.gather(self.cfg(transcripts=["transcripts"]), self.conn)
        self.assertIn("- Prompts typed: 5 (Claude Code transcripts in transcripts)", self.evidence())

    def test_commits_and_ai_co_authors_are_counted_from_git(self):
        repo = self.records / "rig"
        make_repo(repo)
        aiusage.gather(self.cfg(repos=[str(repo)]), self.conn)
        text = self.evidence()
        source = f"(git log of {repo})"
        for line in (f"- Commits: 3 {source}", f"- Commits with an AI co-author: 2 {source}",
                     f"- Commits co-authored with Claude: 1 {source}", f"- Commits co-authored with GitHub Copilot: 1 {source}",
                     f"- First commit: 2026-03-01 {source}", f"- Last commit: 2026-05-03 {source}",
                     f"- First commit with an AI co-author: 2026-04-02 {source}"):
            self.assertIn(line, text)
        self.assertIn("by the author email in its git config", text)
        self.assertNotIn("alex@example.com", text)
        self.assertNotIn("With Claude", text)  # No commit message is copied.
        self.assertNotIn(TYPED, text)

    def test_authors_named_replace_the_repositorys_own(self):
        repo = self.records / "rig"
        make_repo(repo)
        aiusage.gather(self.cfg(repos=[str(repo)], authors=["alex@example.com", "sam@example.com"]), self.conn)
        text = self.evidence()
        self.assertIn(f"- Commits: 4 (git log of {repo})", text)
        self.assertIn(f"- Commits co-authored with Claude: 2 (git log of {repo})", text)
        self.assertIn("by the authors under [ai_usage]", text)

    def test_the_ai_names_are_an_explicit_list(self):
        self.assertIn("Claude", aiusage.AI_COAUTHORS)
        self.assertIn("GitHub Copilot", aiusage.AI_COAUTHORS)
        self.assertEqual(aiusage.ai_named("Claude Opus 5.5 <noreply@anthropic.com>"), "Claude")
        self.assertEqual(aiusage.ai_named("Sam Doe <sam@example.com>"), None)
        self.assertEqual(aiusage.ai_named("Claudette Doe <cd@example.com>"), None)

    def test_a_path_that_isnt_a_repository_or_has_no_commits_says_so(self):
        plain, empty = self.records / "plain", self.records / "empty-repo"
        plain.mkdir(parents=True)
        empty.mkdir(parents=True)
        git(empty, "init", "-q")
        git(empty, "config", "user.email", "alex@example.com")
        aiusage.gather(self.cfg(repos=[str(plain), str(empty), str(self.records / "gone")]), self.conn)
        text = self.evidence()
        self.assertIn(f"- Not read: {plain} isn't a git repository.", text)
        self.assertIn(f"- Not read: {empty} has no commits by you.", text)
        self.assertIn(f"- Not read: {self.records / 'gone'} doesn't exist.", text)

    def test_git_is_only_read(self):
        repo = self.records / "rig"
        make_repo(repo)
        calls = []
        real = subprocess.run

        def spy(cmd, *args, **kw):
            calls.append(cmd)
            return real(cmd, *args, **kw)
        with mock.patch.object(aiusage.subprocess, "run", side_effect=spy):
            aiusage.gather(self.cfg(repos=[str(repo)]), self.conn)
        self.assertTrue(calls)
        self.assertTrue(all(cmd[0] == "git" and cmd[3] in ("rev-parse", "log", "config") for cmd in calls), calls)

    def test_pyrites_own_runs_are_counted_by_kind(self):
        for kind, tokens_in, tokens_out, cost in (("refresh", 1000, 200, 0.5), ("refresh", 3000, 400, 0.25), ("triage", 500, 50, None)):
            self.conn.execute("INSERT INTO claude_runs (ts, kind, input_tokens, output_tokens, cost_usd) VALUES (?, ?, ?, ?, ?)",
                              (f"2026-11-0{1 if kind == 'triage' else 2}T10:00:00+00:00", kind, tokens_in, tokens_out, cost))
        self.conn.commit()
        aiusage.gather(self.cfg(), self.conn)
        text = self.evidence()
        self.assertIn("- Claude runs Pyrite started: 3 (Pyrite's record of its Claude runs)", text)
        self.assertIn("- Refresh resume runs: 2, with 4,000 tokens in, 600 out and $0.75 estimated cost "
                      "(Pyrite's record of its Claude runs)", text)
        self.assertIn("- Judging postings runs: 1, with 500 tokens in, 50 out and no cost recorded "
                      "(Pyrite's record of its Claude runs)", text)
        self.assertIn("- First Claude run: 2026-11-01 (Pyrite's record of its Claude runs)", text)

    def test_the_evidence_is_sealed_when_written(self):
        aiusage.gather(self.cfg(), self.conn)
        self.assertIn("no figures", aiusage.evidence_problem())
        write_transcripts(self.records / "projects")
        aiusage.gather(self.cfg(transcripts=[str(self.records / "projects")]), self.conn)
        self.assertEqual(aiusage.evidence_problem(), None)
        path = self.root / aiusage.FOLDER / aiusage.EVIDENCE
        path.write_text(path.read_text(encoding="utf-8") + "- Commits: 9000 (made up)\n", encoding="utf-8")
        self.assertIn("changed by hand", aiusage.evidence_problem())


class CommandLine492(Workspace):
    def command(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "load_config", return_value=self.settings), \
                mock.patch.object(cli.store, "DB_PATH", Path(self.tmp.name) / "t.db"):
            cli.main(list(argv))
        return out.getvalue()

    def setUp(self):
        super().setUp()
        write_transcripts(self.records / "projects")
        self.settings = self.cfg(transcripts=[str(self.records / "projects")])

    def test_gather_writes_the_evidence_and_says_where(self):
        said = self.command("ai-usage", "gather")
        self.assertIn("profile/ai-usage/evidence.md", said)
        self.assertIn("Prompts typed: 5", self.evidence())

    def test_it_needs_a_workspace_of_your_own(self):
        self.assertIn("ai-usage", cli.NEEDS_WORKSPACE)

    def test_every_option_says_what_it_is(self):
        parser = cli.build_parser()
        sub = next(action for action in parser._actions if isinstance(action, cli.argparse._SubParsersAction))
        command = sub.choices["ai-usage"]
        self.assertFalse(command.allow_abbrev)
        self.assertEqual([a.dest for a in command._actions if not isinstance(a, cli.argparse._HelpAction) and not a.help], [])



if __name__ == "__main__":
    unittest.main()
