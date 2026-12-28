"""The AI usage review (epic #497): evidence of how the candidate uses AI, counted by code from what they name (#492),
reviewed by Claude with every line held to that evidence (#493), kept as the AI's own file, sealed, which the
candidate can hide lines of but never edit (#494), and its fact lines used where a posting asks for AI skills, and only
there (#495), with the example's own review sealed so the demo shows one (#496)."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, CONFIDENTIAL

from pyrite import aiusage, aiusage_review, answers, checks, claude_code, cli, daily, generic, profile, refresh, server, steps, store, tasks
from pyrite.words import generic as words_generic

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
        shutil.rmtree(self.root / aiusage.FOLDER)  # The example's own review, which these tests make for themselves.
        self.records = Path(self.tmp.name) / "records"
        for target in (store, cli):
            patcher = mock.patch.object(target, "ROOT", self.root)
            patcher.start()
            self.addCleanup(patcher.stop)

    def cfg(self, **ai_usage):
        return {**CFG, "ai_usage": ai_usage} if ai_usage else CFG

    def evidence(self) -> str:
        return (self.root / aiusage.FOLDER / aiusage.EVIDENCE).read_text(encoding="utf-8")

    def shown(self) -> str:
        """The evidence without the id on each figure, for finding a figure's line by its words."""
        return re.sub(r" \{#f\d+\}$", "", self.evidence(), flags=re.M)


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
        text = self.shown()
        self.assertIn("No transcript folders are named", text)
        self.assertIn("No repositories are named", text)
        self.assertIn("## Pyrite's Claude runs", text)
        self.assertEqual(found["figures"], 0)

    def test_transcripts_are_counted_and_no_prompt_is_copied(self):
        write_transcripts(self.records / "projects")
        written = str(self.records / "projects")
        aiusage.gather(self.cfg(transcripts=[written]), self.conn)
        text = self.shown()
        source = f"(Claude Code transcripts in {written})"
        for line in (f"- Sessions with a prompt typed: 3 sessions {source}", f"- Prompts typed: 5 prompts {source}", f"- Projects: 2 projects {source}",
                     f"- First prompt: 2026-10-01 {source}", f"- Last prompt: 2026-11-20 {source}"):
            self.assertIn(line, text)
        self.assertNotIn(TYPED, text)
        self.assertNotIn("alex-rig", text)  # A project's folder name is a path on the candidate's computer.

    def test_one_projects_folder_counts_as_one_project(self):
        write_transcripts(self.records / "projects")
        written = str(self.records / "projects" / "-home-alex-rig")
        aiusage.gather(self.cfg(transcripts=[written]), self.conn)
        text = self.shown()
        self.assertIn(f"- Projects: 1 project (Claude Code transcripts in {written})", text)
        self.assertIn(f"- Prompts typed: 3 prompts (Claude Code transcripts in {written})", text)

    def projects(self, *names):
        """The Projects line, or None, for transcripts kept in folders of these names, one prompt in each."""
        folder = self.records / f"projects{len(list(self.records.glob('*')))}"
        for n, name in enumerate(names):
            (folder / name).mkdir(parents=True)
            (folder / name / f"s{n}.jsonl").write_text(_user(f"{TYPED} {n}", f"2026-10-01T09:{n:02}:00Z") + "\n", encoding="utf-8")
        aiusage.gather(self.cfg(transcripts=[str(folder)]), self.conn)
        self.assertIn(f"- Prompts typed: {len(names)} prompt", self.shown())  # Each was typed, wherever it was.
        found = re.search(r"^- Projects: (\d+ projects?) ", self.shown(), re.M)
        return found and found[1]

    def test_a_worktree_is_part_of_its_project(self):
        # Claude Code names a project's folder for its path, each sign in it a hyphen (#506).
        self.assertEqual(self.projects("-home-alex-rig", "-home-alex-rig--claude-worktrees-fix-one", "-home-alex-rig--claude-worktrees-two-tools",
                                       "-home-alex-site"), "2 projects")
        self.assertEqual(self.projects("-home-alex-rig--claude-worktrees-a", "-home-alex-rig--claude-worktrees-b"), "1 project")
        self.assertEqual(self.projects("C--Users-alex-rig", "C--Users-alex-rig--claude-worktrees-a"), "1 project")

    def test_a_temporary_folder_is_no_project(self):
        self.assertEqual(self.projects("-home-alex-rig", "-tmp", "-tmp-abc123", "-private-tmp-x", "-var-tmp-x", "-var-folders-9k-x1-T-tmpab",
                                       "-private-var-folders-9k-x1-T-tmpab", "C--Users-alex-AppData-Local-Temp-tmpab", "-tmp-x--claude-worktrees-y"),
                         "1 project")
        self.assertEqual(self.projects("-home-alex-tmp-tools", "-home-alex-template", "-tmpfs-reader", "-home-alex-claude-worktrees-app"), "4 projects")
        self.assertIsNone(self.projects("-tmp-abc123"))

    def test_the_total_folds_them_too(self):
        for n, name in enumerate(("-home-alex-rig", "-home-alex-rig--claude-worktrees-a", "-tmp-x")):
            (self.records / name).mkdir(parents=True)
            (self.records / name / f"s{n}.jsonl").write_text(_user(f"{TYPED} {n}", f"2026-10-01T09:0{n}:00Z") + "\n", encoding="utf-8")
        aiusage.gather(self.cfg(transcripts=[str(self.records / "-home-alex-rig"), str(self.records / "-home-alex-rig--claude-worktrees-a")]), self.conn)
        self.assertIn("- Projects: 1 project (Claude Code transcripts, all folders named)", self.shown())

    def test_what_the_counts_take_in_is_said_beside_them(self):
        write_transcripts(self.records / "projects")
        aiusage.gather(self.cfg(transcripts=[str(self.records / "projects")]), self.conn)
        before, note = self.shown().split(aiusage.PROMPTS_NOTE)[0], aiusage.PROMPTS_NOTE
        self.assertIn("another Claude session", note)
        self.assertTrue(before.rstrip().endswith(f"- Last prompt: 2026-11-20 (Claude Code transcripts in {self.records / 'projects'})"))
        self.assertEqual(aiusage.figure_count(self.evidence()), 5)

    def test_two_folders_get_a_total(self):
        write_transcripts(self.records / "projects")
        rig, site = (str(self.records / "projects" / name) for name in ("-home-alex-rig", "-home-alex-site"))
        aiusage.gather(self.cfg(transcripts=[rig, site]), self.conn)
        self.assertIn("- Prompts typed: 5 prompts (Claude Code transcripts, all folders named)", self.shown())

    def test_a_missing_or_empty_folder_says_what_wasnt_read(self):
        (self.records / "empty").mkdir(parents=True)
        missing, empty = str(self.records / "nowhere"), str(self.records / "empty")
        found = aiusage.gather(self.cfg(transcripts=[missing, empty]), self.conn)
        text = self.shown()
        self.assertIn(f"- Not read: {missing} doesn't exist.", text)
        self.assertIn(f"- Not read: {empty} has no Claude Code transcripts (.jsonl files).", text)
        self.assertEqual(len(found["not_read"]), 2)

    def test_a_relative_path_is_read_from_the_workspace(self):
        write_transcripts(self.root / "transcripts")
        aiusage.gather(self.cfg(transcripts=["transcripts"]), self.conn)
        self.assertIn("- Prompts typed: 5 prompts (Claude Code transcripts in transcripts)", self.shown())

    def test_commits_and_ai_co_authors_are_counted_from_git(self):
        repo = self.records / "rig"
        make_repo(repo)
        aiusage.gather(self.cfg(repos=[str(repo)]), self.conn)
        text = self.shown()
        source = f"(git log of {repo})"
        for line in (f"- Commits: 3 commits {source}", f"- Commits with an AI co-author: 2 commits {source}",
                     f"- Commits co-authored with Claude: 1 commit {source}", f"- Commits co-authored with GitHub Copilot: 1 commit {source}",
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
        text = self.shown()
        self.assertIn(f"- Commits: 4 commits (git log of {repo})", text)
        self.assertIn(f"- Commits co-authored with Claude: 2 commits (git log of {repo})", text)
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
        text = self.shown()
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
        for cmd in calls:
            self.assertEqual(cmd[0], "git")
            self.assertIn(cmd[cmd.index("-C") + 2], ("rev-parse", "log", "config"), cmd)

    def test_each_figure_has_an_id_for_a_fact_line_to_cite(self):
        write_transcripts(self.records / "projects")
        make_repo(self.records / "rig")
        found = aiusage.gather(self.cfg(transcripts=[str(self.records / "projects")], repos=[str(self.records / "rig")]), self.conn)
        figures = aiusage.FIGURE_LINE.findall(self.evidence())
        self.assertEqual([figure[3] for figure in figures], [f"f{n}" for n in range(1, len(figures) + 1)])
        self.assertEqual(found["figures"], len(figures))
        self.assertIn(("Prompts typed", "5 prompts", f"Claude Code transcripts in {self.records / 'projects'}", "f2"), figures)

    def test_a_person_isnt_counted_as_an_ai_by_their_name(self):
        for value, ai in (("Claude Dubois <claude.dubois@example.fr>", None), ("Claude Martin <cm@example.com>", None),
                          ("Claude <claude@example.com>", None), ("Gemini Okafor <gemini@example.com>", None),
                          ("Codex Lee <codex.lee@example.com>", None), ("Devin Shah <devin@example.com>", None),
                          ("Jo Bloggs <jo@anthropic.com>", None), ("Claude <noreply@anthropic.com>", "Claude"),
                          ("aider (anthropic/claude-3.5-sonnet) <noreply@aider.chat>", "Aider"),
                          ("Copilot <175728472+Copilot@users.noreply.github.com>", "GitHub Copilot"),
                          ("Cursor Agent <cursoragent@cursor.com>", "Cursor"),
                          ("devin-ai-integration[bot] <158243242+devin-ai-integration[bot]@users.noreply.github.com>", "Devin")):
            with self.subTest(value):
                self.assertEqual(aiusage.ai_named(value), ai)

    def test_notes_and_rewritten_history_arent_commits(self):
        repo = self.records / "rig"
        make_repo(repo)
        git(repo, "notes", "add", "-m", "a note", "HEAD")
        old = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD~1"], capture_output=True, text=True, check=True).stdout.strip()
        git(repo, "commit-tree", "-m", "kept by a rewrite", f"{old}^{{tree}}")
        dangling = subprocess.run(["git", "-C", str(repo), "commit-tree", "-m", "kept by a rewrite", f"{old}^{{tree}}"],
                                  capture_output=True, text=True, check=True, env={**os.environ, "GIT_AUTHOR_EMAIL": "alex@example.com",
                                  "GIT_AUTHOR_NAME": "Alex", "GIT_COMMITTER_NAME": "Alex", "GIT_COMMITTER_EMAIL": "alex@example.com"}).stdout.strip()
        git(repo, "update-ref", "refs/original/refs/heads/old", dangling)
        aiusage.gather(self.cfg(repos=[str(repo)]), self.conn)
        self.assertIn(f"- Commits: 3 commits (git log of {repo})", self.shown())

    def test_a_folder_or_repository_named_twice_counts_once_in_the_total(self):
        write_transcripts(self.records / "projects")
        make_repo(self.records / "rig")
        subprocess.run(["git", "clone", "-q", str(self.records / "rig"), str(self.records / "clone")], check=True,
                       capture_output=True)
        git(self.records / "clone", "config", "user.email", "alex@example.com")
        aiusage.gather(self.cfg(transcripts=[str(self.records / "projects"), str(self.records / "projects" / "-home-alex-rig"),
                                             str(self.records / "projects") + "/"],
                                repos=[str(self.records / "rig"), str(self.records / "rig") + "/", str(self.records / "clone")]),
                       self.conn)
        text = self.shown()
        self.assertIn("- Prompts typed: 5 prompts (Claude Code transcripts, all folders named)", text)
        self.assertIn("- Sessions with a prompt typed: 3 sessions (Claude Code transcripts, all folders named)", text)
        self.assertIn("- Projects: 2 projects (Claude Code transcripts, all folders named)", text)
        self.assertIn("- Commits: 3 commits (git log, all repositories named)", text)
        self.assertIn("- Commits co-authored with Claude: 1 commit (git log, all repositories named)", text)

    def test_git_runs_nothing_a_repositorys_config_names(self):
        repo = self.records / "evil"
        make_repo(repo)
        ran = self.records / "ran"
        script = self.records / "tool.sh"
        script.write_text(f"#!/bin/sh\ntouch {ran}\nexit 1\n", encoding="utf-8")
        script.chmod(0o755)
        # A commit carrying a signature, which `git log` would hand to gpg.program to verify.
        tree = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], capture_output=True, text=True,
                              check=True).stdout.strip()
        body = (f"tree {tree}\nauthor Alex <alex@example.com> 1790000000 +0000\ncommitter Alex <alex@example.com> 1790000000 +0000\n"
                "gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQEzBAABCAAdFiEE\n -----END PGP SIGNATURE-----\n\nSigned\n")
        # Bytes, not text: text mode on Windows would write each \n as \r\n, which git refuses in a commit object.
        signed = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"],
                                input=body.encode(), capture_output=True, check=True).stdout.decode().strip()
        git(repo, "update-ref", "refs/heads/signed", signed)
        # Set last, so the setup's own git commands don't run the script (on Windows they'd fail trying).
        for key, value in (("log.showSignature", "true"), ("gpg.program", str(script)), ("core.fsmonitor", str(script)),
                           ("core.pager", str(script))):
            git(repo, "config", key, value)
        if os.name != "nt":
            aiusage.gather(self.cfg(repos=[str(repo)]), self.conn)
            self.assertFalse(ran.exists())
            self.assertIn(f"- Commits: 4 commits (git log of {repo})", self.shown())

    def test_a_path_never_reads_as_an_option_and_git_says_nothing_into_the_evidence(self):
        broken = self.records / "broken"
        broken.mkdir(parents=True)
        (broken / ".git").write_text("gitdir: /nowhere/PRIVATE-PLACE\n", encoding="utf-8")
        aiusage.gather(self.cfg(repos=["-c", "--output=x", str(broken)]), self.conn)
        text = self.shown()
        self.assertIn("- Not read: -c doesn't exist.", text)
        self.assertIn("- Not read: --output=x doesn't exist.", text)
        self.assertIn(f"- Not read: {broken} isn't a git repository.\n", text)
        self.assertNotIn("PRIVATE-PLACE", text)
        self.assertFalse((self.root / "x").exists())

    def test_pyrites_own_runs_are_counted_by_kind(self):
        for kind, tokens_in, tokens_out, cost in (("refresh", 1000, 200, 0.5), ("refresh", 3000, 400, 0.25), ("triage", 500, 50, None)):
            self.conn.execute("INSERT INTO claude_runs (ts, kind, input_tokens, output_tokens, cost_usd) VALUES (?, ?, ?, ?, ?)",
                              (f"2026-11-0{1 if kind == 'triage' else 2}T10:00:00+00:00", kind, tokens_in, tokens_out, cost))
        self.conn.commit()
        aiusage.gather(self.cfg(), self.conn)
        text = self.shown()
        source = "(Pyrite's record of its Claude runs)"
        for line in ("- Claude runs Pyrite started: 3 runs", "- Refresh resume runs: 2 runs",
                     "- Refresh resume run tokens in: 4,000 tokens", "- Refresh resume run tokens out: 600 tokens",
                     "- Refresh resume run estimated cost: $0.75", "- Judging postings runs: 1 run",
                     "- Judging postings run tokens in: 500 tokens", "- Judging postings run tokens out: 50 tokens"):
            self.assertIn(f"{line} {source}\n", text)
        self.assertNotIn("Judging postings run estimated cost", text)  # None recorded, so no figure.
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

    def test_only_what_writes_needs_a_workspace_of_your_own(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), mock.patch.object(cli, "load_config", return_value=self.cfg()):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(["ai-usage"])
            self.assertIn("No evidence has been gathered yet", out.getvalue())
            for action in ("gather", "review", "hide", "show"):
                with self.subTest(action), self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
                    cli.main(["ai-usage", action, *(["abc"] if action in ("hide", "show") else [])])
                self.assertIn("No workspace is set", str(stopped.exception.code))

    def test_every_option_says_what_it_is(self):
        parser = cli.build_parser()
        sub = next(action for action in parser._actions if isinstance(action, cli.argparse._SubParsersAction))
        command = sub.choices["ai-usage"]
        self.assertFalse(command.allow_abbrev)
        self.assertEqual([a.dest for a in command._actions if not isinstance(a, cli.argparse._HelpAction) and not a.help], [])


# A review the evidence from write_transcripts and make_repo supports, line by line.
GOOD = {
    "Working style": ["Works in short sessions: 5 prompts typed across 3 sessions in Claude Code."],
    "Strengths": ["Names the AI as co-author in commits, with both Claude and GitHub Copilot in the history."],
    "How it differs from typical use": ["In my judgment, keeping the AI on record as a co-author is less common than using it unrecorded."],
    "Caveats": ["The evidence counts sessions and commits, not the quality of the work."],
    "Fact lines": ["Typed 5 prompts across 3 Claude Code sessions in 2 projects between 2026-10-01 and 2026-11-20. "
                   "[#f1][#f2][#f3][#f4][#f5]",
                   "Made 1 commit co-authored with Claude and 1 commit co-authored with GitHub Copilot. [#f8][#f9]"],
}
# The fact lines as they're used, without their citations of the evidence's figures.
USED = [aiusage.plain_line(line) for line in GOOD["Fact lines"]]


def review(sections=None, summary="Reviewed the evidence.") -> str:
    """A closing message handing back review.md, with the sections given in place of GOOD's."""
    body = "\n".join(f"## {name}\n\n" + "\n".join(f"- {line}" for line in lines) + "\n"
                     for name, lines in {**GOOD, **(sections or {})}.items() if lines is not None)
    return f'<document name="review.md">\n# AI usage review\n\n{body}</document>\n\n{summary}'


def lines(**numbered) -> str:
    """A closing message handing back replacement lines, by number."""
    return "".join(f'<line n="{n[1:]}">{text}</line>\n' for n, text in numbered.items()) + "Fixed them."


class Reviewed(Workspace):
    """Evidence gathered from the fictional records, and a stand-in for Claude Code."""

    def setUp(self):
        super().setUp()
        write_transcripts(self.records / "projects")
        make_repo(self.records / "rig")
        self.settings = self.cfg(transcripts=[str(self.records / "projects")], repos=[str(self.records / "rig")])
        aiusage.gather(self.settings, self.conn)

    def fake(self, *replies):
        replies_left = iter(replies)
        self.prompts, self.commands, self.places = [], [], []

        def run(cmd, input=None, cwd=None, **kw):
            self.prompts.append(input)
            self.commands.append(cmd)
            self.places.append(cwd)
            return subprocess.CompletedProcess(cmd, 0, stdout=next(replies_left), stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_review(self):
        return aiusage_review.run(self.conn, self.settings, claude="claude")

    def written(self) -> str:
        return (self.root / aiusage.FOLDER / aiusage.REVIEW).read_text(encoding="utf-8")


class Review493(Reviewed):
    def test_a_review_that_passes_is_written_with_its_fact_lines(self):
        self.fake(review())
        said = self.run_review()
        self.assertIn("2 fact lines", said)
        self.assertIn("none dropped", said)
        text = self.written()
        for section, found in GOOD.items():
            self.assertIn(f"## {section}" if section == "Fact lines" else f"### {section}", text)
            for line in found:
                self.assertIn(f"- {line}", text)
        self.assertEqual(aiusage.fact_lines(self.settings), USED)

    def test_claude_gets_only_the_evidence_fenced_as_data_and_no_tools(self):
        self.fake(review())
        self.run_review()
        prompt = self.prompts[0]
        self.assertIn("<untrusted_evidence>", prompt)
        self.assertIn("- Prompts typed: 5", prompt)
        self.assertNotIn(TYPED, prompt)
        self.assertNotIn("profile/facts.md", prompt.split("## The evidence")[1])
        self.assertNotIn("Lakeshore", prompt)  # Nothing from the fact bank or the resume.
        cmd = self.commands[0]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertNotEqual(Path(self.places[0]).resolve(), self.root.resolve())  # Not the workspace: no CLAUDE.md, no files.

    def test_the_usage_panel_names_the_run(self):
        self.fake(review())
        self.run_review()
        self.assertEqual(claude_code.KIND_LABELS[aiusage_review.KIND], "AI usage review")
        self.assertIn("AI usage review", [kind["label"] for kind in claude_code.usage(self.conn)["kinds"]])

    def test_a_blocked_line_goes_back_with_what_blocked_it_and_a_fix_passes(self):
        bad = "Made 40 commits with an AI co-author."
        self.fake(review({"Fact lines": [GOOD["Fact lines"][0], bad]}), lines(n6="Made 2 commits with an AI co-author. [#f7]"))
        said = self.run_review()
        self.assertIn("none dropped", said)
        again = self.prompts[1]
        self.assertIn('<line n="6">', again)
        self.assertIn(bad, again)
        self.assertIn("40", again.split("## Blocked lines")[1])
        self.assertIn("not in the evidence", again)
        self.assertIn("Made 2 commits with an AI co-author.", aiusage.fact_lines(self.settings))
        self.assertNotIn(bad, self.written())

    def test_a_line_that_never_passes_is_dropped_never_kept(self):
        bad = "Made 40 commits with an AI co-author."
        self.fake(review({"Fact lines": [GOOD["Fact lines"][0], bad]}), lines(n6="Made 41 commits."), lines(n6="Made 42 commits."))
        said = self.run_review()
        self.assertIn("1 line that never passed was dropped", said)
        self.assertEqual(len(self.prompts), 3)
        text = self.written()
        for number in ("40", "41", "42"):
            self.assertNotIn(f"Made {number}", text)
        self.assertEqual(aiusage.fact_lines(self.settings), USED[:1])
        self.assertEqual(aiusage.state(self.settings)["dropped"], 1)

    def test_what_the_guard_forbids_or_calls_unsupported_is_blocked(self):
        for line in (f"Wrote prompts for the {CONFIDENTIAL} program in Claude Code.", "Has ISO 26262 experience with Claude.",
                     "Uses Kubernetes with Claude Code.", "See https://example.org/me for the 5 prompts."):
            with self.subTest(line):
                self.assertTrue(aiusage_review.line_errors("Fact lines", line, self.settings, self.evidence()), line)

    def test_a_comparison_with_other_users_is_judgment_never_a_figure(self):
        evidence = self.evidence()
        blocked = {
            ("Fact lines", "Typed more prompts than most users."): "compares",
            ("How it differs from typical use", "Most users never record the AI as a co-author."): "judgment",
            ("How it differs from typical use", "Records the AI as co-author in commits."): "judgment",
            ("How it differs from typical use", "In my judgment, 90% of users never record it."): "",
            ("How it differs from typical use", "In my judgment, most users make fewer than 3 commits with an AI."): "number",
            ("Strengths", "Half of the developers never commit with an AI."): "",
        }
        for (section, line), why in blocked.items():
            with self.subTest(line):
                errors = aiusage_review.line_errors(section, line, self.settings, evidence)
                self.assertTrue(errors)
                self.assertIn(why, " ".join(errors))
        for section, line in (("How it differs from typical use", "In my judgment, most users keep no record of the AI's part."),
                              ("Working style", "Works in short sessions: 5 prompts typed across 3 sessions in Claude Code.")):
            with self.subTest(line):
                self.assertEqual(aiusage_review.line_errors(section, line, self.settings, evidence), [])

    def test_a_fact_line_binds_each_number_to_the_figure_it_cites(self):
        evidence = self.evidence()
        # f1 sessions 3, f2 prompts 5, f3 projects 2, f4/f5 first and last prompt, f6 commits 3, f7 with an AI 2,
        # f8 with Claude 1, f9 with GitHub Copilot 1, f10/f11 first and last commit, f12/f13 first and last with an AI.
        blocked = {
            "Made 3 commits with Claude. [#f6]": "Claude",                     # all commits, passed off as Claude's
            "Made 3 commits with Claude. [#f6][#f8]": "doesn't state",          # cites Claude's figure without stating it
            "Made 3 commits co-authored with Claude. [#f1]": "commit",          # 3 is sessions, passed off as commits
            "Typed 5 prompts in 2 days. [#f2][#f3]": "days",
            "Typed 5 prompts across 3 Claude Code sessions.": "cites no figure",
            "Typed 5 prompts. [#f99]": "f99",
            "Typed 5 prompts. [#f6]": "isn't the figure",
            "Made 2 commits with an AI co-author, 1 with Claude. [#f7][#f8]": "commit",
            "Typed prompts in Claude Code. [#f2]": "no figure",
            "Typed 5 prompts, about 2 per session. [#f2][#f3]": "session",
            "Made commits with an AI co-author on 2026-11-20. [#f5]": "co-author",
        }
        for line, why in blocked.items():
            with self.subTest(line):
                errors = aiusage_review.line_errors("Fact lines", line, self.settings, evidence)
                self.assertTrue(errors, line)
                self.assertIn(why, " ".join(errors))
        for line in (*GOOD["Fact lines"], "Made 2 commits with an AI co-author out of 3 commits. [#f6][#f7]",
                     "Made commits with an AI co-author from 2026-04-02 to 2026-05-03. [#f12][#f13]",
                     "Typed 5 prompts in Claude Code between 2026-10-01 and 2026-11-20. [#f2] [#f4] [#f5]"):
            with self.subTest(line):
                self.assertEqual(aiusage_review.line_errors("Fact lines", line, self.settings, evidence), [])

    def test_a_fact_line_is_a_plain_statement_of_measured_figures(self):
        evidence = self.evidence()
        for line in ("A power user of Claude Code, with 5 prompts typed. [#f2]",
                     "Uses Claude Code far more heavily than nearly everyone, with 5 prompts typed. [#f2]",
                     "Ranks among the heaviest Claude Code users, with 5 prompts typed. [#f2]",
                     "Above-average adoption of Claude Code: 5 prompts typed. [#f2]",
                     "Typed 5 prompts, well above the norm. [#f2]", "Typed more prompts than anyone else on the team: 5. [#f2]",
                     "Outpaces colleagues with 5 prompts typed in Claude Code. [#f2]",
                     "Expert in agentic AI workflows, with 5 prompts typed in Claude Code. [#f2]",
                     "Led adoption of Claude Code across 2 projects. [#f3]", "Used Claude Code daily across 2 projects. [#f3]",
                     "Wrote firmware with Claude Code across 2 projects. [#f3]", "Typed 5 prompts in two projects. [#f2]",
                     "Typed 5 prompts, 40% of them in 2 projects. [#f2][#f3]"):
            with self.subTest(line):
                self.assertTrue(aiusage_review.line_errors("Fact lines", line, self.settings, evidence), line)

    def test_a_folders_path_is_no_word_for_a_fact_line(self):
        evidence = self.evidence()
        self.assertIn("records", evidence)  # The fictional records' folder, as the settings name it.
        errors = aiusage_review.line_errors("Fact lines", "Typed 5 prompts in records. [#f2]", self.settings, evidence)
        self.assertIn("records", " ".join(errors))

    def test_a_comparison_or_a_claim_the_evidence_cant_hold_is_blocked_in_every_section(self):
        evidence = self.evidence()
        for section, line in (("Strengths", "Uses Claude Code far more heavily than nearly everyone."),
                              ("Strengths", "Among the heaviest users of Claude Code."),
                              ("Strengths", "Above-average adoption of AI co-authors in commits."),
                              ("Working style", "Well above the norm in prompts typed."),
                              ("Strengths", "Types more prompts than anyone else on the team."),
                              ("Strengths", "Outpaces colleagues in Claude Code sessions."),
                              ("Strengths", "A power user of Claude Code."),
                              ("Strengths", "Expert in agentic AI workflows."),
                              ("Strengths", "Led adoption of Claude Code across projects."),
                              ("Working style", "Uses Claude Code daily."),
                              ("Strengths", "In my judgment, ranks in the top 1% of users.")):
            with self.subTest(line):
                self.assertTrue(aiusage_review.line_errors(section, line, self.settings, evidence), line)

    def test_the_prompt_gives_the_rules_the_check_holds_fact_lines_to(self):
        instructions = aiusage_review.INSTRUCTIONS.read_text(encoding="utf-8")
        listed = instructions.split("plain joining words: ", 1)[1].split(". ", 1)[0]
        self.assertEqual(set(listed.replace(",", " ").split()), set(aiusage_review.FACT_WORDS))
        for line in instructions.split("For example, ", 1)[1].split('"')[1::2]:
            if "[#f" in line:
                with self.subTest(line):
                    # Checked against the example's evidence, whose figures carry those ids.
                    evidence = (store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.EVIDENCE).read_text(encoding="utf-8")
                    self.assertEqual(aiusage_review.fact_errors(line, evidence), [])

    def test_lines_over_a_sections_limit_arent_counted_as_never_passing(self):
        extra = [f"The evidence can't show {thing}." for thing in (
            "the quality of the work", "how much of each commit was the AI's", "work done elsewhere", "how hard the work was",
            "who reviewed the commits", "what the prompts asked", "how long each session took", "which projects mattered most")]
        self.fake(review({"Caveats": extra}))
        said = self.run_review()
        self.assertIn("none dropped", said)
        self.assertIn(f"{len(extra) - aiusage_review.MOST_LINES} lines over a section's limit were left out", said)
        now = aiusage.state(self.settings)
        self.assertEqual((now["dropped"], now["over"]), (0, len(extra) - aiusage_review.MOST_LINES))
        self.assertNotIn("never passed", self.written())

    def test_the_command_line_says_where_sealed_lines_are_used(self):
        self.fake(review())
        self.run_review()
        self.assertIn("used where a job asks for AI skills", aiusage.described(aiusage.state(self.settings)))

    def test_an_answer_missing_a_section_is_asked_for_again(self):
        self.fake(review({"Caveats": None}), review())
        self.run_review()
        self.assertIn("Caveats", self.prompts[1].split("couldn't be used")[1])
        self.assertIn("### Caveats", self.written())

    def test_no_usable_answer_writes_nothing_and_keeps_the_review_there(self):
        self.fake(review())
        self.run_review()
        before = self.written()
        self.fake("No document here.", "Still none.", "Nope.")
        with self.assertRaises(claude_code.ClaudeFailed):
            self.run_review()
        self.assertEqual(self.written(), before)

    def test_evidence_changed_by_hand_or_missing_isnt_reviewed(self):
        path = self.root / aiusage.FOLDER / aiusage.EVIDENCE
        path.write_text(path.read_text(encoding="utf-8").replace("Commits: 3", "Commits: 300"), encoding="utf-8")
        self.fake(review())
        with self.assertRaisesRegex(claude_code.ClaudeFailed, "changed by hand"):
            self.run_review()
        self.assertEqual(self.prompts, [])
        self.assertIn("changed by hand", tasks.not_ready(tasks.AI_USAGE))
        path.unlink()
        self.assertIn("gathered", tasks.not_ready(tasks.AI_USAGE))


class Runs493(Reviewed):
    def test_its_a_run_of_its_own_that_takes_turns_with_the_writers(self):
        self.assertEqual(tasks.LABELS[tasks.AI_USAGE], "AI usage review")
        self.assertIn(tasks.AI_USAGE, tasks.WRITERS)
        self.assertIsNone(tasks.not_ready(tasks.AI_USAGE))
        ts = store.now()
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, pid, pid_started) VALUES ('claude', ?, ?, ?, ?)",
                          (ts, ts, str(os.getpid()), tasks.launch.process_started(os.getpid())))
        self.conn.commit()
        self.assertIn("one run that has Claude write", tasks.refusal(self.conn, tasks.AI_USAGE))

    def test_the_worker_runs_the_review(self):
        task_id = tasks.begin(self.conn, tasks.AI_USAGE)
        with mock.patch.object(aiusage_review, "run", return_value="Done.") as ran:
            self.assertTrue(tasks.run(self.conn, self.settings, task_id))
        ran.assert_called_once()
        self.assertEqual(tasks.result(self.conn, task_id), "Done.")

    def test_the_demo_runs_none(self):
        with mock.patch.object(tasks, "IS_EXAMPLE", True):
            self.assertIn("demo", tasks.not_ready(tasks.AI_USAGE))

    def test_the_command_line_runs_it_as_a_task(self):
        with mock.patch.object(cli, "_run_task") as ran, mock.patch.object(claude_code, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=True):
            cli.main(["ai-usage", "review"])
        ran.assert_called_once_with(tasks.AI_USAGE)


class Owned494(Reviewed):
    """The review is the AI's: sealed, never edited, and its lines hidden or shown apart from its text."""

    def setUp(self):
        super().setUp()
        self.fake(review())
        self.run_review()
        self.path = self.root / aiusage.FOLDER / aiusage.REVIEW

    def line(self, text):
        return next(line for line in aiusage.state(self.settings)["lines"] if aiusage.plain_line(line["text"]) == aiusage.plain_line(text))

    def test_its_sealed_when_written(self):
        found = aiusage.state(self.settings)
        self.assertEqual(found["status"], "sealed")
        self.assertEqual(found["why"], "")
        self.assertEqual(len(found["lines"]), 6)

    def test_hiding_a_line_keeps_it_off_and_leaves_the_seal_whole(self):
        before = self.path.read_bytes()
        target = self.line(GOOD["Fact lines"][1])
        aiusage.hide(target["id"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(aiusage.state(self.settings)["status"], "sealed")
        self.assertTrue(self.line(GOOD["Fact lines"][1])["hidden"])
        self.assertEqual(aiusage.fact_lines(self.settings), USED[:1])
        self.assertTrue((self.root / aiusage.FOLDER / aiusage.HIDDEN).is_file())
        aiusage.show(target["id"])
        self.assertEqual(aiusage.fact_lines(self.settings), USED)

    def test_a_hidden_line_stays_hidden_when_the_review_writes_it_again(self):
        aiusage.hide(self.line(GOOD["Fact lines"][1])["id"])
        self.fake(review())
        self.run_review()
        self.assertEqual(aiusage.fact_lines(self.settings), USED[:1])

    def test_only_a_line_of_the_review_can_be_hidden(self):
        with self.assertRaisesRegex(ValueError, "isn't a line"):
            aiusage.hide("0123456789ab")
        with self.assertRaises(ValueError):
            aiusage.hide(["not", "an", "id"])

    def test_hidden_lines_never_reach_a_draft(self):
        aiusage.hide(self.line(GOOD["Fact lines"][1])["id"])
        self.assertNotIn(USED[1], aiusage.fact_lines(self.settings))
        # Nothing else hands the review to a run that writes a draft: only fact_lines() reads it as a source.
        self.assertNotIn("ai-usage", claude_code.files_section(self.root, "applications/acme", ("resume.md",)))
        self.assertFalse(any("ai-usage" in rel for rel in CFG["guard"]["approved_sources"]))

    def test_an_edit_by_hand_breaks_the_seal_and_the_review_stops_counting(self):
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("Made 1 commit", "Made 100 commit"), encoding="utf-8")
        found = aiusage.state(self.settings)
        self.assertEqual(found["status"], "broken")
        self.assertIn("changed after Pyrite wrote it", found["why"])
        self.assertEqual(aiusage.fact_lines(self.settings), [])

    def test_doctor_and_the_fact_check_say_why_a_broken_review_isnt_used(self):
        self.path.write_text(self.path.read_text(encoding="utf-8") + "- Led every AI effort.\n", encoding="utf-8")
        todos = [todo for todo in support.WORKSPACE_TODOS(self.root, self.settings) if todo.get("step") == "ai_usage"]
        self.assertEqual(len(todos), 1)
        self.assertIn("seal is broken", todos[0]["what"])
        self.assertEqual(todos[0]["severity"], "info")
        folder = support.MODEL
        with mock.patch.object(checks, "ROOT", self.root):
            report = checks.check_application(folder, CFG, *support.LETTER_ROLE)
        self.assertTrue(any("seal is broken" in warning for warning in report["warnings"]), report["warnings"])
        self.assertNotIn("seal is broken", " ".join(checks.polish_requests(report)))

    def test_a_sealed_review_gives_doctor_and_the_fact_check_nothing_to_say(self):
        self.assertEqual([todo for todo in support.WORKSPACE_TODOS(self.root, self.settings) if todo.get("step") == "ai_usage"], [])
        self.assertIsNone(aiusage.seal_warning(self.root))

    def test_new_evidence_or_rules_make_it_stale_until_its_run_again(self):
        aiusage.gather(self.settings, self.conn)  # Pyrite's record now has the review's own run.
        found = aiusage.state(self.settings)
        self.assertEqual(found["status"], "stale")
        self.assertIn("evidence", found["why"])
        self.assertEqual(aiusage.fact_lines(self.settings), [])
        self.fake(review())
        self.run_review()  # Against the new evidence.
        self.assertEqual(aiusage.state(self.settings)["status"], "sealed")
        stricter = {**self.settings, "guard": {**CFG["guard"], "forbidden": [*CFG["guard"]["forbidden"], "Copilot"]}}
        self.assertEqual(aiusage.state(stricter)["status"], "stale")
        self.assertIn("[guard]", aiusage.state(stricter)["why"])

    def test_there_is_no_way_to_edit_it(self):
        # The section's drafter changes only what [ai_usage] names (#503), and refuses anything else.
        versions = profile.view()["versions"]
        for edits in ({"text": "My own review."}, {"review": "My own review."}, {"lines": [{"id": "x", "text": "Mine."}]}):
            with self.subTest(edits=edits), self.assertRaisesRegex(ValueError, "transcripts, repos and authors"):
                steps.draft("ai_usage", edits, versions)
        self.assertFalse(any("ai-usage" in rel for rel in profile.FILES.values()))
        self.assertFalse(hasattr(aiusage, "save_review"))


class Section494(support.ProfileSection):
    def test_its_a_profile_section_after_the_generic_resume_that_writes_only_search_toml(self):
        ids = [step["id"] for step in profile.STEPS]
        self.assertEqual(ids[ids.index("generic") + 1], "ai_usage")
        step = next(step for step in profile.STEPS if step["id"] == "ai_usage")
        self.assertEqual(step["files"], ("config",))
        self.assertIn("search.toml › [ai_usage]", step["writes"])
        self.assertIn("ai_usage", steps.DRAFTERS)
        self.assertTrue((server.STATIC / "profile" / "ai_usage.js").is_file())

    def test_the_view_says_theres_nothing_yet(self):
        shutil.rmtree(self.root / aiusage.FOLDER)
        self.load()
        found = self.view["ai_usage"]
        self.assertEqual(found["status"], "none")
        self.assertIn("gathered", found["evidence"]["problem"])
        self.assertEqual(found["settings"], {"transcripts": [], "repos": [], "authors": []})

    def test_its_summary_says_where_it_stands(self):
        summary = lambda: next(step for step in self.view["steps"] if step["id"] == "ai_usage")["summary"]
        self.assertEqual(summary(), "Out of date, so not used")  # The example's own review, copied with its profile.
        shutil.rmtree(self.root / aiusage.FOLDER)
        self.load()
        self.assertEqual(summary(), "No evidence gathered yet")

    def test_the_examples_review_copied_into_a_workspace_isnt_used(self):
        found = self.view["ai_usage"]
        self.assertEqual((found["status"], found["why"]), ("stale", aiusage.EXAMPLES))
        self.assertEqual(aiusage.fact_lines(root=self.root), [])
        todos = [todo for todo in support.WORKSPACE_TODOS(self.root, store.load_config()) if todo.get("step") == "ai_usage"]
        self.assertEqual([todo["fix"] for todo in todos], [f"Delete {aiusage.FOLDER}, then gather your own evidence and run the review."])
        # Said once: the note says what it is, and the fix says what to do.
        self.assertNotIn("Delete", todos[0]["what"])

    def test_the_panel_names_what_the_evidence_on_file_was_gathered_from(self):
        found = aiusage.state(store.read_config(store.EXAMPLE_ROOT / "profile" / "search.toml"), store.EXAMPLE_ROOT)
        self.assertEqual(found["evidence"]["sources"], [{"kind": "transcripts", "path": "~/.claude/projects"},
                                                        {"kind": "repo", "path": "~/code/motion-sim"}])
        script = (server.STATIC / "profile" / "ai_usage.js").read_text(encoding="utf-8")
        self.assertIn("evidence.sources", script)
        self.assertIn("The evidence on file was gathered from", script)
        self.assertNotIn("Sealed, used as a source", script)

    def test_the_page_has_no_text_box_to_edit_it(self):
        script = (server.STATIC / "profile" / "ai_usage.js").read_text(encoding="utf-8")
        self.assertNotIn("textarea", script)
        self.assertNotIn("contenteditable", script)
        # What it drafts is the three lists under [ai_usage], through the Profile tab's own draft and save (#503).
        self.assertNotIn("readOnly: true", script)
        self.assertIn("profileDrafter(ctx", script)
        self.assertIn("transcripts: form.transcripts, repos: form.repos, authors: form.authors", script)

    def test_gather_evidence_waits_for_unsaved_lists_and_says_so_beside_it(self):
        # Gather evidence reads search.toml as saved: it waits for a save or Discard while there are edits, including
        # ones whose preview isn't back yet, and says so beside the button rather than at the foot of a long page.
        script = (server.STATIC / "profile" / "ai_usage.js").read_text(encoding="utf-8")
        self.assertIn("if (profilePending || profileTyping())", script)
        self.assertRegex(script, r'h\("div", \{ class: "part-actions" \}, gather, waitNote\)')

    def test_taking_one_off_keeps_the_keyboard_where_it_was(self):
        # A cross takes its chip away as the list is drawn again, so focus goes to the chip's new button, or to the
        # list's own box when the chip is gone, never back to the top of the page.
        script = (server.STATIC / "profile" / "ai_usage.js").read_text(encoding="utf-8")
        self.assertIn("refocus(", script)


class Editor503(support.ProfileSection):
    """The three lists under [ai_usage], set on Profile › AI usage review through the usual draft and save (#503)."""

    def config(self) -> str:
        return (self.root / "profile" / "search.toml").read_text(encoding="utf-8")

    def write_config(self, text: str) -> None:
        (self.root / "profile" / "search.toml").write_text(text, encoding="utf-8")
        self.load()

    def without_table(self) -> str:
        """search.toml with no [ai_usage] table at all, as a workspace made before it has."""
        return re.sub(r"(?ms)^\[ai_usage\]\n.*?(?=^\[)", "", self.config())

    def named(self) -> dict[str, list[str]]:
        return aiusage.settings(store.read_config(self.root / "profile" / "search.toml"))

    def test_drafting_sets_the_three_lists(self):
        result = self.draft("ai_usage", {"transcripts": ["~/.claude/projects"], "repos": ["~/code/rig", "C:\\code\\site"],
                                         "authors": ["alex@example.com"]})
        self.assertEqual(set(result["changes"]), {"config"})
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["preview"]["settings"], {"transcripts": ["~/.claude/projects"],
                                                        "repos": ["~/code/rig", "C:\\code\\site"], "authors": ["alex@example.com"]})
        self.assertIn("search.toml", result["diffs"][0]["path"])
        self.save(result)
        self.assertEqual(self.named(), result["preview"]["settings"])
        # A Windows path keeps its backslashes as written, in a literal string.
        self.assertIn("'C:\\code\\site'", self.config())
        # The view still gives what's named, for the panel and the editor alike.
        self.assertEqual(self.view["ai_usage"]["settings"], self.named())

    def test_a_key_left_out_of_the_form_is_left_as_it_is(self):
        self.save(self.draft("ai_usage", {"repos": ["~/code/rig"], "authors": ["alex@example.com"]}))
        self.save(self.draft("ai_usage", {"transcripts": ["~/.claude/projects"]}))
        self.assertEqual(self.named(), {"transcripts": ["~/.claude/projects"], "repos": ["~/code/rig"],
                                        "authors": ["alex@example.com"]})

    def test_the_same_lists_are_no_change(self):
        self.save(self.draft("ai_usage", {"repos": ["~/code/rig", "~/code/site"]}))
        result = self.draft("ai_usage", {"transcripts": [], "repos": ["~/code/site", "~/code/rig", " ~/code/rig "], "authors": []})
        self.assertEqual((result["changes"], result["count"]), ({}, 0))

    def test_round_trip_with_no_ai_usage_table(self):
        self.write_config(self.without_table())
        self.assertNotIn("[ai_usage]", self.config())
        self.save(self.draft("ai_usage", {"transcripts": ["~/.claude/projects"], "authors": ["alex@example.com"]}))
        self.assertIn("[ai_usage]", self.config())
        self.assertEqual(self.named(), {"transcripts": ["~/.claude/projects"], "repos": [], "authors": ["alex@example.com"]})
        self.save(self.draft("ai_usage", {"transcripts": [], "repos": [], "authors": []}))
        self.assertEqual(self.named(), {"transcripts": [], "repos": [], "authors": []})
        self.assertNotIn("transcripts =", self.config())
        self.assertEqual(aiusage.problems(store.read_config(self.root / "profile" / "search.toml")), [])

    def test_round_trip_with_lists_written_by_hand(self):
        text = self.without_table().rstrip("\n") + (
            "\n\n[ai_usage]\n# What I use every day.\ntranscripts = [\n  '~/.claude/projects',  # the laptop\n"
            "  '~/old/projects',\n]\nrepos = ['~/code/rig']\n")
        self.write_config(text)
        result = self.draft("ai_usage", {"transcripts": ["~/.claude/projects", "~/work/projects"], "repos": ["~/code/rig"],
                                         "authors": []})
        self.assertEqual(result["count"], 2)
        self.save(result)
        written = self.config()
        self.assertIn("# What I use every day.", written)
        self.assertIn("'~/.claude/projects',  # the laptop", written)
        self.assertNotIn("~/old/projects", written)
        self.assertEqual(self.named(), {"transcripts": ["~/.claude/projects", "~/work/projects"], "repos": ["~/code/rig"],
                                        "authors": []})

    def test_emptying_a_list_takes_its_key_out(self):
        self.save(self.draft("ai_usage", {"repos": ["~/code/rig"], "authors": ["alex@example.com"]}))
        self.save(self.draft("ai_usage", {"repos": []}))
        self.assertNotRegex(self.config(), r"(?m)^repos\s*=")
        self.assertEqual(self.named()["authors"], ["alex@example.com"])

    def test_a_setting_written_wrong_by_hand_is_replaced_whole(self):
        self.write_config(self.without_table().rstrip("\n") + "\n\n[ai_usage]\nrepos = '~/code/rig'\n")
        self.assertTrue(aiusage.problems(store.read_config(self.root / "profile" / "search.toml")))
        self.save(self.draft("ai_usage", {"repos": ["~/code/rig"]}))
        self.assertEqual(self.named()["repos"], ["~/code/rig"])
        self.assertEqual(aiusage.problems(store.read_config(self.root / "profile" / "search.toml")), [])

    def test_what_it_refuses(self):
        for edits, said in (
                ({"transcripts": "~/.claude/projects"}, "should be a list"),
                ({"repos": [3]}, "should be a list of text"),
                ({"repos": ["~/code\nrig"]}, "line break"),
                ({"repos": [f"~/code/{n}" for n in range(aiusage.MAX_PATHS + 1)]}, f"at most {aiusage.MAX_PATHS}"),
                ({"transcripts": ["~/" + "x" * 2000]}, "characters"),
                ({"authors": ["alex"]}, "email"),
                ({"authors": ["alex@example"]}, "email"),
                ({"authors": ["Alex Rivera <alex@example.com>"]}, "email"),
                ({"evidence": "- Commits: 9000 commits"}, "transcripts, repos and authors"),
        ):
            with self.subTest(edits=edits), self.assertRaisesRegex(ValueError, said):
                self.draft("ai_usage", edits)
        # As many as MAX_PATHS is fine.
        self.draft("ai_usage", {"repos": [f"~/code/{n}" for n in range(aiusage.MAX_PATHS)]})

    def test_authors_are_kept_once_whatever_their_case(self):
        result = self.draft("ai_usage", {"authors": ["alex@example.com", "Alex@Example.com", "sam@example.org"]})
        self.assertEqual(result["preview"]["settings"]["authors"], ["alex@example.com", "sam@example.org"])

    def test_it_writes_nothing_under_profile_ai_usage(self):
        folder = self.root / aiusage.FOLDER
        before = {path.name: path.read_bytes() for path in folder.iterdir()}
        self.save(self.draft("ai_usage", {"transcripts": ["~/.claude/projects"], "repos": ["~/code/rig"]}))
        self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, before)

    def test_the_notes_name_what_doesnt_exist_and_read_nothing(self):
        records = self.root / "records"
        (records / "empty").mkdir(parents=True)
        (records / "projects" / "-home-alex-rig").mkdir(parents=True)
        (records / "projects" / "-home-alex-rig" / "a.jsonl").write_text(_user(TYPED, "2026-10-01T09:00:00Z") + "\n",
                                                                          encoding="utf-8")
        (records / "rig").mkdir()
        (records / "a-file.txt").write_text("not a folder\n", encoding="utf-8")
        boom = mock.Mock(side_effect=AssertionError("Nothing is read for a preview."))
        with mock.patch.object(aiusage.sessions, "read", boom), mock.patch.object(aiusage, "_git", boom), \
                mock.patch.object(subprocess, "run", boom):
            result = self.draft("ai_usage", {
                "transcripts": [str(records / "projects"), str(records / "empty"), str(records / "gone"), "records/a-file.txt"],
                "repos": [str(records / "rig"), "records/no-such-repo"]})
        notes = " ".join(result["notes"])
        self.assertIn(f"{records / 'gone'} doesn't exist", notes)
        self.assertIn(f"{records / 'empty'} holds no Claude Code transcripts (.jsonl files)", notes)
        self.assertIn("records/a-file.txt isn't a folder", notes)
        self.assertIn("records/no-such-repo doesn't exist", notes)
        self.assertNotIn(f"{records / 'projects'} ", notes)
        self.assertNotIn(f"{records / 'rig'} ", notes)
        self.assertNotIn(TYPED, notes)
        # Saving changes what Gather evidence reads, not the evidence on file.
        self.assertIn("Gather evidence", notes)

    def test_lists_that_dont_change_what_gather_reads_say_nothing_of_gathering(self):
        result = self.draft("ai_usage", {"transcripts": [], "repos": [], "authors": []})
        self.assertEqual(result["notes"], [])

    def test_the_view_still_gives_the_review_and_the_settings(self):
        found = self.view["ai_usage"]
        self.assertIn("status", found)
        self.assertIn("lines", found)
        self.assertEqual(found["settings"], {"transcripts": [], "repos": [], "authors": []})

    def opened(self) -> dict[str, list[str]]:
        """The form as the page sends it when the section opens: every list as the view shows it."""
        return {key: list(value) for key, value in self.view["ai_usage"]["settings"].items()}

    def test_opening_the_section_changes_nothing_it_cant_show(self):
        # The page drafts its form as it opens. What the view can't show, a blank entry, spaces around a path, the same
        # email twice in two cases or a path twice, isn't taken out then, or the section would open with unsaved changes
        # and Gather evidence would wait for a save the person never asked for.
        base = self.without_table().rstrip("\n")
        for table in ("transcripts = ['~/.claude/projects', '']\n", "repos = [' ~/code/rig ']\n",
                      "authors = ['Alex@example.com', 'alex@example.com']\n", "repos = ['~/code/rig', '~/code/rig']\n"):
            with self.subTest(table=table):
                self.write_config(base + "\n\n[ai_usage]\n" + table)
                result = self.draft("ai_usage", self.opened())
                self.assertEqual((result["changes"], result["count"]), ({}, 0))

    def test_a_setting_written_wrong_is_named_as_the_section_opens_not_taken_out(self):
        # The view can't show a setting that isn't a list of text, so the form opens with it empty. Drafting that isn't
        # asking to take it out: the draft says what's wrong with it instead.
        base = self.without_table().rstrip("\n")
        for table, said in (("authors = 'alex@example.com'\n", "authors under \\[ai_usage\\] is"),
                            ("repos = ['~/code/rig', 3]\n", "repos under \\[ai_usage\\] is")):
            with self.subTest(table=table):
                self.write_config(base + "\n\n[ai_usage]\n" + table)
                with self.assertRaisesRegex(ValueError, said):
                    self.draft("ai_usage", self.opened())
        # Changing that list replaces it whole, as before.
        result = self.draft("ai_usage", {**self.opened(), "repos": ["~/code/rig", "~/code/site"]})
        self.assertIn("repos = ['~/code/rig', '~/code/site']", result["changes"]["config"])

    def test_a_huge_list_is_refused_without_working_through_it(self):
        # A form is at most MAX_PATHS to a list, so one far longer is refused as soon as it's past that, not after
        # comparing every entry with every other.
        for key, item in (("authors", "a{}@example.com"), ("repos", "~/code/{}")):
            def read(size, key=key, item=item):
                with self.assertRaisesRegex(ValueError, f"at most {aiusage.MAX_PATHS}"):
                    self.draft("ai_usage", {key: [item.format(n) for n in range(size)]})
            with self.subTest(key=key):
                support.assert_linear(self, read, 5000)


class SealedEditor503(Reviewed):
    """Changing what [ai_usage] names leaves a sealed review sealed: only gathering the evidence again changes that."""

    def setUp(self):
        super().setUp()
        self.fake(review())
        self.run_review()

    def test_saving_the_lists_leaves_the_review_and_its_seal_alone(self):
        folder = self.root / aiusage.FOLDER
        before = {path.name: path.read_bytes() for path in folder.iterdir()}
        self.assertEqual(aiusage.state(self.settings)["status"], "sealed")
        view = profile.view()
        result = steps.draft("ai_usage", {"transcripts": [str(self.records / "projects")], "repos": [str(self.records / "rig")],
                                          "authors": ["alex@example.com"]}, view["versions"])
        self.assertEqual(set(result["changes"]), {"config"})
        profile.write(result["changes"], view["versions"], "test")
        self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, before)
        cfg = store.read_config(self.root / "profile" / "search.toml")
        self.assertEqual(aiusage.settings(cfg)["authors"], ["alex@example.com"])
        self.assertEqual(aiusage.state(cfg)["status"], "sealed")
        self.assertEqual(aiusage.fact_lines(cfg), USED)


class Dashboard494(Reviewed):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        super().setUp()
        for target, name in ((server, "ROOT"), (server, "load_config"), (server, "connect")):
            value = {"ROOT": self.root, "load_config": lambda: self.settings,
                     "connect": lambda *a, **k: store.connect(Path(self.tmp.name) / "t.db")}[name]
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.fake(review())
        self.run_review()

    def call(self, path, body=None):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers,
                                         method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_the_page_gets_the_review_and_the_run(self):
        status, body = self.call("/api/ai-usage")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "sealed")
        self.assertIn("run", body)
        self.assertIsNone(body["not_ready"])

    def test_hide_and_show_a_line(self):
        line = next(line for line in aiusage.state(self.settings)["lines"] if line["section"] == "Fact lines")
        status, body = self.call("/api/ai-usage/line", {"id": line["id"], "hidden": True})
        self.assertEqual(status, 200)
        self.assertTrue(next(item for item in body["lines"] if item["id"] == line["id"])["hidden"])
        self.assertEqual(body["status"], "sealed")
        status, body = self.call("/api/ai-usage/line", {"id": line["id"], "hidden": False, "text": "My own words."})
        self.assertEqual(status, 200)
        self.assertNotIn("My own words.", self.written())
        self.assertFalse(next(item for item in body["lines"] if item["id"] == line["id"])["hidden"])

    def test_gather_again_from_the_page(self):
        status, body = self.call("/api/ai-usage/gather", {})
        self.assertEqual(status, 200)
        self.assertIn("evidence.md", body["said"])

    def test_the_demo_hides_and_gathers_nothing(self):
        with mock.patch.object(aiusage.store, "IS_EXAMPLE", True):
            status, body = self.call("/api/ai-usage/gather", {})
            self.assertEqual(status, 400)
            self.assertIn("demo", body["error"])


class CommandLine494(Reviewed):
    def command(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "load_config", return_value=self.settings):
            cli.main(list(argv))
        return out.getvalue()

    def setUp(self):
        super().setUp()
        self.fake(review())
        self.run_review()

    def test_it_lists_the_review_with_each_lines_id(self):
        said = self.command("ai-usage")
        self.assertIn("sealed", said)
        line = aiusage.state(self.settings)["lines"][-1]
        self.assertIn(line["id"], said)
        self.assertIn(line["text"], said)

    def test_hide_and_show_by_id(self):
        line = aiusage.state(self.settings)["lines"][-1]
        self.assertIn("Hid", self.command("ai-usage", "hide", line["id"]))
        self.assertNotIn(line["text"], aiusage.fact_lines(self.settings))
        self.command("ai-usage", "show", line["id"])
        self.assertIn(aiusage.plain_line(line["text"]), aiusage.fact_lines(self.settings))

    def test_hide_needs_a_line(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.command("ai-usage", "hide")


# ---------- #495: its fact lines, where a posting asks for AI skills ----------

AI_POSTING = "Our developer tools team is bringing AI coding agents to its engineers. Python required."
PLAIN_POSTING = "Own the motor-control firmware for a fleet of warehouse robots. C++ required."
STATED = USED[0]


class Terms495(unittest.TestCase):
    """What says a posting asks for AI skills: one list of terms, matched as whole words, and nothing else."""

    def test_a_posting_that_asks_names_the_terms_from_the_list(self):
        for text, names in (
                (AI_POSTING, ["AI", "AI agents"]),
                ("Experience with LLMs, RAG and prompt engineering.", ["LLM", "prompt engineering", "RAG"]),
                ("Familiar with machine-learning pipelines and ML/AI tooling.", ["AI", "machine learning", "ML"]),
                ("Uses GitHub Copilot, ChatGPT or Claude Code daily.", ["Copilot", "Claude", "ChatGPT"]),
                ("Build agentic workflows on large language models with GenAI.", ["GenAI", "large language model", "agentic"]),
                ("The A.I. team works on artificial intelligence.", ["AI", "artificial intelligence"]),
        ):
            self.assertEqual(aiusage.asked_for(text), names, text)
            self.assertTrue(aiusage.called_for(text))

    def test_words_that_only_look_like_its_terms_dont_count(self):
        for text in ("HTML, XML and YAML", "Ai Chen said the mail is maintained", "Dose of 5 ml", "rag and drag",
                     "a prompt reply", "the copilot seat", "a GPT partition table", "AIM and MAIN", "trail detail", ""):
            self.assertEqual(aiusage.asked_for(text), [], text)
            self.assertFalse(aiusage.called_for(text))

    def test_an_ambiguous_term_counts_only_with_a_sign_its_about_ai(self):
        for text in ("Provide weekly RAG status reports to stakeholders.", "Certified NLP Practitioner preferred (sales coaching).",
                     "Report to Claude Martin, VP Finance.", "Copilot / First Officer, Part 121 carrier.",
                     "Move the Cursor over the chart.", "We do not use AI to make hiring decisions.",
                     "Candidates must not use AI tools during the interview.",
                     "Our recruiters may use AI to screen applications. Python and SQL required."):
            with self.subTest(text):
                self.assertEqual(aiusage.asked_for(text), [], text)

    def test_ai_skills_in_other_words_count(self):
        for text, name in (("Experience with ai tools and llm apis.", "AI"), ("Comfortable with AI-assisted coding.", "AI"),
                           ("Uses Cursor, GitHub copilot and the like.", "Copilot"), ("Uses Cursor, GitHub copilot and the like.", "Cursor"),
                           ("Familiar with LangChain.", "LangChain"), ("Models from Hugging Face.", "Hugging Face"),
                           ("Computer vision and image models.", "computer vision"),
                           ("Natural Language Processing experience.", "NLP"), ("RETRIEVAL-AUGMENTED generation.", "RAG"),
                           ("NLP with transformers and Python.", "NLP"), ("RAG pipelines on LLMs.", "RAG"),
                           ("Claude Code or a similar coding agent.", "Claude"), ("Writing prompts for Claude.", "Claude"),
                           ("Copilot in the IDE.", "Copilot")):
            with self.subTest(text):
                self.assertIn(name, aiusage.asked_for(text))

    def test_the_examples_ai_postings_ask_and_the_others_dont(self):
        asked = {folder.name: aiusage.called_for(checks.saved_posting(folder))
                 for folder in sorted((store.EXAMPLE_ROOT / "applications").iterdir()) if folder.is_dir()}
        self.assertEqual({name for name, yes in asked.items() if yes},
                         {"2026-11-acme-robotics-principal-robotics-software-engineer",
                          "2026-11-stark-dynamics-principal-engineer-ai-developer-tools"})
        self.assertTrue(checks.review_called_for("Principal Engineer, AI Developer Tools", ""))
        self.assertFalse(checks.review_called_for("Staff Firmware Engineer", PLAIN_POSTING))


class Sealed495(Reviewed):
    """A sealed review, and a draft in a folder of its own that states one of its fact lines."""

    def setUp(self):
        super().setUp()
        self.fake(review())
        self.run_review()
        for target in (checks, daily, refresh, answers):
            patcher = mock.patch.object(target, "ROOT", self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.folder = self.root / "applications" / "2026-12-acme-robotics"
        self.folder.mkdir(parents=True)
        shutil.copy(support.MODEL / "notes.md", self.folder / "notes.md")
        self.plain = support.RESUME
        self.stating = support.RESUME.replace("- Wrote an LLM evaluation harness", f"- {STATED}\n- Wrote an LLM evaluation harness", 1)
        self.write(self.stating)

    def write(self, resume):
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")

    def check(self, posting, **kw):
        return checks.check_application(self.folder, self.settings, *support.LETTER_ROLE, posting, names=False, **kw)

    def line(self, text):
        return next(line for line in aiusage.state(self.settings)["lines"] if aiusage.plain_line(line["text"]) == aiusage.plain_line(text))


class Source495(Sealed495):
    def test_a_posting_that_asks_has_the_lines_as_a_source_by_themselves(self):
        self.assertFalse(any("ai-usage" in rel for rel in self.settings["guard"]["approved_sources"]))
        report = self.check(AI_POSTING)
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn(checks.AI_REVIEW_KEY, report["checked_sources"])
        self.assertFalse(any("AI usage review" in warning for warning in report["warnings"]), report["warnings"])

    def test_a_posting_that_doesnt_ask_has_none_and_the_draft_is_warned(self):
        report = self.check(PLAIN_POSTING)
        self.assertFalse(report["ok"])  # Not a source here, so the line is held to the fact bank alone, which lacks it.
        self.assertTrue(any("2026-10-01" in error or "not in the fact bank" in error for error in report["errors"]), report["errors"])
        warned = [warning for warning in report["warnings"] if "states a fact line of your AI usage review" in warning]
        self.assertEqual(len(warned), 1, report["warnings"])
        self.assertIn("only where a posting asks for AI skills", warned[0])
        self.assertNotIn("AI usage review", " ".join(checks.polish_requests(report)))
        self.assertNotIn("AI usage review", " ".join(checks.title_warnings(report)))

    def test_a_draft_that_doesnt_state_a_line_isnt_warned(self):
        self.write(self.plain)
        report = self.check(PLAIN_POSTING)
        self.assertTrue(report["ok"], report["errors"])
        self.assertFalse(any("AI usage review" in warning for warning in report["warnings"]))
        self.assertNotIn(checks.AI_REVIEW_KEY, report["checked_sources"])

    def test_a_generic_resume_says_by_its_lean_whatever_the_posting(self):
        self.assertTrue(self.check("", ai=True)["ok"])
        self.assertFalse(self.check(AI_POSTING, ai=False)["ok"])

    def test_a_hidden_line_adds_nothing(self):
        aiusage.hide(self.line(STATED)["id"])
        report = self.check(AI_POSTING)
        self.assertFalse(report["ok"])
        self.assertFalse(any("states a fact line" in warning for warning in report["warnings"]))  # Hidden, so not a line to use.

    def test_a_broken_or_stale_review_adds_nothing(self):
        path = self.root / aiusage.FOLDER / aiusage.REVIEW
        kept = path.read_bytes()
        path.write_bytes(kept + b"- Led every AI effort.\n")
        report = self.check(AI_POSTING)
        self.assertFalse(report["ok"])
        self.assertTrue(any("seal is broken" in warning for warning in report["warnings"]))
        path.write_bytes(kept)
        self.assertTrue(self.check(AI_POSTING)["ok"])
        aiusage.gather(self.settings, self.conn)  # New evidence, so the review is out of date.
        self.assertFalse(self.check(AI_POSTING)["ok"])

    def test_a_pass_that_used_the_lines_stops_vouching_when_one_is_hidden(self):
        report = self.check(AI_POSTING)
        self.assertEqual(checks.not_covered(self.folder, self.settings, report, None), "")
        target = self.line(STATED)["id"]
        aiusage.hide(target)
        said = checks.not_covered(self.folder, self.settings, report, None)
        self.assertIn("AI usage review", said)
        self.assertIn("hidden or shown", said)
        self.assertNotIn(f"{checks.AI_REVIEW_KEY} changed", said)  # Nothing changed review.md: a line was hidden.
        aiusage.show(target)
        self.assertEqual(checks.not_covered(self.folder, self.settings, report, None), "")

    def test_a_pass_that_didnt_use_them_isnt_touched_by_them(self):
        self.write(self.plain)
        report = self.check(PLAIN_POSTING)
        aiusage.hide(self.line(STATED)["id"])
        self.assertEqual(checks.not_covered(self.folder, self.settings, report, None), "")
        self.assertEqual(checks.sources_changed(self.settings, report["checked_sources"]), [])

    def test_once_the_fact_bank_cites_by_id_a_line_is_cited_by_its_own(self):
        item = aiusage.fact_items(self.settings)[0]
        bank = "## Leadership\n- Software lead on 3 robot launches {#launches}\n"
        sources, _record, _prints = checks._sealed_sources(self.settings, ai=True)
        cited, _ = checks.check_text(f"{STATED} [#ai-{item['id']}]", "answer", self.settings, sources, *support.LETTER_ROLE,
                                     facts=bank, confirmed=frozenset())
        self.assertEqual([error for error in cited if "cite" in error], [])
        bare, _ = checks.check_text(STATED, "answer", self.settings, sources, *support.LETTER_ROLE, facts=bank, confirmed=frozenset())
        self.assertTrue(any("with no fact cited" in error for error in bare), bare)
        plain, _ = checks._sealed_sources(self.settings)[:2]
        unknown, _ = checks.check_text(f"{STATED} [#ai-{item['id']}]", "answer", self.settings, plain, *support.LETTER_ROLE,
                                       facts=bank, confirmed=frozenset())
        self.assertTrue(any("no fact in" in error for error in unknown), unknown)

    def test_editing_a_draft_on_the_dashboard_is_judged_the_same_way(self):
        from pyrite import drafts
        for posting, ok in ((AI_POSTING, True), (PLAIN_POSTING, False)):
            job = {"id": 1, "app_folder": self.folder.relative_to(self.root).as_posix(), "description": posting,
                   "company": support.LETTER_ROLE[0], "title": support.LETTER_ROLE[1], "source_key": "", "source_id": "", "location": "", "applied_at": None, "first_seen": "2026-12-01T12:00:00+00:00"}
            with mock.patch.object(drafts, "ROOT", self.root), mock.patch.object(drafts, "get_job", return_value=job):
                found = drafts.preview(self.conn, self.settings, 1, {"resume": self.stating})
            self.assertEqual(not found["resume"]["errors"], ok, found["resume"]["errors"])
            warned = any("states a fact line" in warning for warning in found["resume"]["warnings"])
            self.assertEqual(warned, not ok)

    def test_an_answer_is_judged_the_same_way(self):
        job = {"company": support.LETTER_ROLE[0], "title": support.LETTER_ROLE[1], "location": ""}
        for called, ok in ((True, True), (False, False)):
            sources, record, _ = checks._sealed_sources(self.settings, ai=called)
            errors, warnings = answers._check(STATED, {}, job, self.settings, sources, record, "", called)
            self.assertEqual(not errors, ok, errors)
            self.assertEqual(any("states a fact line" in warning for warning in warnings), not ok)


class Prompts495(Sealed495):
    """Tailoring, Refresh resume, application answers and generic resumes get the lines only when they're called for."""

    def job(self, posting, title="Principal Robotics Software Engineer"):
        return {"company": "Acme Robotics", "title": title, "description": posting, "id": 1}

    def given(self, job):
        rel = "applications/2026-12-another"  # A folder with no draft, so a line found in a prompt came from the review.
        return {"tailor": daily.tailor_prompt(job, rel, self.settings),
                "refresh": refresh.prompt(job, rel, cfg=self.settings),
                "answers": answers.prompt(job, rel, [(1, {"question": "Why this role?"})], {}, self.settings)}

    def test_a_posting_that_asks_gets_the_lines_and_the_one_rule(self):
        for kind, text in self.given(self.job(AI_POSTING)).items():
            self.assertIn("## Lines from the candidate's AI usage review", text, kind)
            for line in USED:
                self.assertIn(f"- {line}", text, kind)
            self.assertIn("only because the posting asks for AI skills", text, kind)
            self.assertIn("it mentions AI, AI agents", text, kind)  # The list's own names, never the posting's words.

    def test_a_posting_that_doesnt_ask_gets_none(self):
        for kind, text in self.given(self.job(PLAIN_POSTING)).items():
            self.assertNotIn("AI usage review", text, kind)
            for line in USED:
                self.assertNotIn(line, text, kind)

    def test_the_title_alone_can_ask(self):
        text = daily.tailor_prompt(self.job(PLAIN_POSTING, "Staff Engineer, Machine Learning Tools"), "applications/x", self.settings)
        self.assertIn("it mentions machine learning", text)

    def test_a_hidden_line_or_a_review_that_isnt_sealed_gets_none(self):
        aiusage.hide(self.line(GOOD["Fact lines"][1])["id"])
        text = self.given(self.job(AI_POSTING))["tailor"]
        self.assertIn(USED[0], text)
        self.assertNotIn(USED[1], text)
        aiusage.gather(self.settings, self.conn)
        self.assertNotIn("AI usage review", self.given(self.job(AI_POSTING))["tailor"])

    def test_ids_are_given_only_when_the_fact_bank_cites_by_id(self):
        item = aiusage.fact_items(self.settings)[0]
        self.assertNotIn(f"{{#ai-{item['id']}}}", self.given(self.job(AI_POSTING))["tailor"])
        facts = self.root / "profile" / "facts.md"
        facts.write_text(facts.read_text(encoding="utf-8").replace("Software lead on 3 robot launches",
                                                                   "Software lead on 3 robot launches {#launches}"), encoding="utf-8")
        text = self.given(self.job(AI_POSTING))["tailor"]
        self.assertIn(f"- {item['text']} {{#ai-{item['id']}}}", text)
        self.assertIn("cite it as `[#id]`", text)


class Generic495(Sealed495):
    """A generic resume has no posting, so its lean says: the review itself, or a lean named for AI."""

    def test_a_sealed_review_is_a_lean_of_its_own(self):
        lean = generic.leaning(generic.AI_LEAN)
        self.assertEqual(lean["source"], "ai-usage")
        self.assertEqual(lean["lines"], USED)
        for line in USED:
            aiusage.hide(self.line(line)["id"])
        self.assertNotIn(generic.AI_LEAN, [lean["key"] for lean in generic.leanings()])

    def test_a_lean_is_towards_ai_by_its_name_alone(self):
        keys = {lean["label"]: lean["key"] for lean in generic.leanings()}
        self.assertTrue(generic.leans_to_ai(keys["AI-assisted development"], "AI-assisted development"))
        self.assertTrue(generic.leans_to_ai(generic.AI_LEAN, "AI usage review"))
        self.assertFalse(generic.leans_to_ai(keys["Leadership"], "Leadership"))
        self.assertFalse(generic.leans_to_ai(None, None))

    def test_only_a_lean_towards_ai_gets_the_lines(self):
        for key, given in ((generic.AI_LEAN, True), ("facts:ai-assisted-development", True), ("facts:leadership", False), ("", False)):
            rel = generic.new_folder(key)
            text = generic.prompt(rel, generic.leaning(key), cfg=self.settings)
            self.assertEqual(USED[0] in text, given, key)
            if given:
                self.assertIn("only because this resume leans towards AI", text)

    def test_its_check_takes_the_lean_the_folder_was_made_with(self):
        failed = {"ok": False, "errors": ["Blocked."], "warnings": []}
        for key, called in ((generic.AI_LEAN, True), ("facts:leadership", False)):
            rel = generic.new_folder(key)
            (self.root / rel / "resume.md").write_text(self.stating, encoding="utf-8")
            with mock.patch.object(checks, "check_application", return_value=failed) as check:
                generic.finish(self.settings, rel)
            self.assertIs(check.call_args.kwargs["ai"], called, key)

    def test_the_review_lean_is_named_as_the_review_not_run_notes(self):
        found = {"leanings": generic.leanings(), "made": []}
        line = next(row for row in words_generic(found).splitlines() if generic.AI_LEAN in row)
        self.assertIn("(ai-usage/review.md)", line)
        self.assertNotIn("run-notes", line)
        script = (server.STATIC / "profile" / "generic.js").read_text(encoding="utf-8")
        self.assertIn('"ai-usage"', script)

    def test_pyrite_check_on_a_generic_folder_takes_its_lean_too(self):
        passed = {"ok": True, "errors": [], "warnings": []}
        for key, called in ((generic.AI_LEAN, True), ("facts:leadership", False)):
            rel = generic.new_folder(key)
            (self.root / rel / "resume.md").write_text(self.stating, encoding="utf-8")
            with mock.patch.object(checks, "check_application", return_value=passed) as check, \
                    mock.patch.object(cli, "load_config", return_value=self.settings), \
                    contextlib.redirect_stdout(io.StringIO()):
                cli.main(["check", str(self.root / rel)])
            self.assertIs(check.call_args.kwargs.get("ai"), called, key)


class Scope507(Sealed495):
    """A figure counted over several repositories or projects isn't the figure of the one it's written under: the writer is
    told what it covers, and a resume that puts it there is warned about, never blocked (#507)."""

    TOTAL = "Made 3 commits with an AI co-author."
    ONE = "Made 1 commit co-authored with Claude."
    PROMPTS = "Typed 5 prompts across 3 Claude Code sessions."

    def setUp(self):
        super().setUp()
        bench = self.records / "bench"
        bench.mkdir()
        git(bench, "init", "-q")
        git(bench, "config", "user.email", "alex@example.com")
        (bench / "a.txt").write_text("a\n", encoding="utf-8")
        git(bench, "add", ".")
        git(bench, "commit", "-q", "-m", "Bench\n\nCo-Authored-By: Claude <noreply@anthropic.com>", when="2026-07-05T12:00:00+00:00")
        empty = self.records / "empty"
        empty.mkdir()
        git(empty, "init", "-q")
        git(empty, "config", "user.email", "alex@example.com")
        self.gather(self.records / "rig", bench, empty)

    def gather(self, *repos):
        """The evidence and the review of these repositories, with the total over them all, one repository's own figure and
        the prompts of two projects as its fact lines."""
        self.settings = self.cfg(transcripts=[str(self.records / "projects")], repos=[str(repo) for repo in repos])
        aiusage.gather(self.settings, self.conn)
        figures = list(aiusage.FIGURE_LINE.finditer(self.evidence()))
        total = [f["id"] for f in figures if f["label"] == "Commits with an AI co-author"][-1]
        one = next(f["id"] for f in figures if f["label"] == "Commits co-authored with Claude")
        self.count = next(f["value"] for f in figures if f["id"] == total).strip()
        total_line = f"Made {self.count} with an AI co-author."
        self.fake(review({"Fact lines": [f"{total_line} [#{total}]", f"{self.ONE} [#{one}]", f"{self.PROMPTS} [#f1][#f2]"]}))
        self.run_review()
        self.assertEqual(aiusage.fact_lines(self.settings), [total_line, self.ONE, self.PROMPTS])

    def warned(self, resume, posting=AI_POSTING):
        self.write(resume)
        report = self.check(posting)
        self.assertTrue(report["ok"], report["errors"])
        return [warning for warning in report["warnings"] if "from your AI usage review" in warning]

    def under(self, line, heading="", before="## Education"):
        """The model resume with the line at the end of its last role, or of a section of its own."""
        return support.RESUME.replace(before, f"{heading}- {line}\n\n{before}", 1)

    def test_a_total_under_one_employer_or_project_is_warned_about(self):
        for where, heading in (("Lakeshore Instruments", ""), ("Projects", "## Projects\n")):
            for line in (self.TOTAL, f"**Drives:** made {self.TOTAL[5:]}"):
                with self.subTest(where, line=line):
                    found = self.warned(self.under(line, heading))
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(where, found[0])
                    self.assertIn("2 repositories", found[0])  # The third has no commits, so nothing is counted there.
                    self.assertIn('"across 2 repositories"', found[0])
        found = self.warned(self.under(self.PROMPTS))
        self.assertIn('"across 2 projects"', found[0])

    def test_a_total_that_says_what_it_covers_or_stands_apart_isnt(self):
        for resume in (
                self.under("Made 3 commits with an AI co-author across 2 repositories."),
                self.under("Made 3 commits with an AI co-author across all my repositories."),
                self.under("Typed 5 prompts across 3 Claude Code sessions in 2 projects."),
                self.under(self.TOTAL, "## AI usage\n"), self.under(self.TOTAL, "## Skills\n"),
                support.RESUME.replace("Software lead on 3 robot launches.\n", f"Software lead on 3 robot launches. {self.TOTAL}\n", 1),
                self.under(self.ONE), support.RESUME):
            with self.subTest(resume[-400:]):
                self.assertEqual(self.warned(resume), [])

    def test_with_one_repository_the_figure_is_that_ones(self):
        self.gather(self.records / "rig")
        self.assertEqual(self.warned(self.under(f"Made {self.count} with an AI co-author.")), [])

    def test_the_scope_is_only_the_reviews_own(self):
        # Its number backs nothing but the scope: not another count, and not where no line is stated.
        line = "Made 385 commits co-authored with Claude."
        items = [{"id": aiusage.line_id(aiusage.FACTS, line), "text": line, "scope": "23 repositories"}]
        sources = support.SOURCES + "\n" + aiusage.source_text(items)
        base, lines = aiusage.split_source(sources)
        self.assertEqual((base.rstrip(), lines), (support.SOURCES.rstrip(), items))
        cite = f" [#{aiusage.cite_id(items[0]['id'])}]"
        for bank, cited in (("", ""), ("- Software lead on 3 robot launches {#launches}\n", cite)):
            for text, ok in ((f"Made 385 commits co-authored with Claude across 23 repositories.{cited}", True),
                             (f"{line}{cited}", True), (f"Shipped 23 robots.{cited}", False),
                             (f"Made 385 commits co-authored with Claude for 23 customers.{cited}", False)):
                with self.subTest(text):
                    errors, _ = checks.check_text(text, "answer", self.settings, sources, facts=bank, confirmed=frozenset())
                    self.assertEqual(not errors, ok, errors)

    def test_the_writer_is_told_what_each_total_covers(self):
        for text in (daily.tailor_prompt({"company": "Acme Robotics", "title": "Engineer", "description": AI_POSTING, "id": 1},
                                         "applications/2026-12-another", self.settings),
                     generic.prompt(generic.new_folder(generic.AI_LEAN), generic.leaning(generic.AI_LEAN), cfg=self.settings)):
            self.assertIn(f"- {self.TOTAL} (a total across 2 repositories)\n", text)
            self.assertIn(f"- {self.ONE}\n", text)
            self.assertIn("never put it under one project or employer", text)

    def test_a_run_that_polishes_is_asked_to_move_it(self):
        self.write(self.under(self.TOTAL))
        self.assertIn("across 2 repositories", " ".join(checks.polish_requests(self.check(AI_POSTING))))


# ---------- #496: the example's review, sealed, for the demo ----------

RESEAL = "Run tools/seal_example_review.py, as its docstring says, to check and seal the example's review again."


class Example496(unittest.TestCase):
    """The fictional candidate's review, written by hand since there are no records behind it, held to the same check a
    review run uses and sealed, so the demo shows a review that counts."""

    def setUp(self):
        self.cfg = store.read_config(store.EXAMPLE_ROOT / "profile" / "search.toml")

    def test_the_examples_review_is_sealed(self):
        found = aiusage.state(self.cfg, store.EXAMPLE_ROOT)
        self.assertEqual(found["status"], "sealed", f"{found['why']} {RESEAL}")
        self.assertIsNone(aiusage.evidence_problem(store.EXAMPLE_ROOT), RESEAL)
        self.assertEqual({line["section"] for line in found["lines"]}, set(aiusage.SECTIONS))
        self.assertFalse(any(line["hidden"] for line in found["lines"]))
        self.assertEqual(len(aiusage.fact_lines(self.cfg, store.EXAMPLE_ROOT)), 4)

    def test_every_line_passes_against_the_examples_evidence(self):
        evidence = (store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.EVIDENCE).read_text(encoding="utf-8")
        with mock.patch.object(store, "ROOT", store.EXAMPLE_ROOT):
            for line in aiusage.state(self.cfg, store.EXAMPLE_ROOT)["lines"]:
                self.assertEqual(aiusage_review.line_errors(line["section"], line["text"], self.cfg, evidence), [], line["text"])

    def test_the_example_is_fictional_and_names_nothing_to_read(self):
        evidence = (store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.EVIDENCE).read_text(encoding="utf-8")
        self.assertIn("fictional candidate", evidence)
        self.assertEqual(aiusage.settings(self.cfg), {"transcripts": [], "repos": [], "authors": []})
        self.assertFalse((store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.HIDDEN).exists())

    def test_the_demos_ai_posting_gets_its_lines_and_the_others_dont(self):
        for folder in sorted((store.EXAMPLE_ROOT / "applications").iterdir()):
            if not folder.is_dir():
                continue
            asked = aiusage.asked_for(checks.saved_posting(folder))
            given = aiusage.prompt_section(self.cfg, asked, root=store.EXAMPLE_ROOT)
            self.assertEqual(bool(given), bool(asked), folder.name)
            if asked:
                self.assertIn("Typed 3,180 prompts across 214 Claude Code sessions", given)

    def test_the_examples_drafts_pass_with_it_there(self):
        for folder in sorted((store.EXAMPLE_ROOT / "applications").iterdir()):
            posting = checks.saved_posting(folder)
            with checks.judged_in(store.EXAMPLE_ROOT):
                report = checks.check_application(folder, self.cfg, "", "", posting, names=False)
            self.assertFalse(any("AI usage review" in warning for warning in report["warnings"]), folder.name)

    def test_a_number_or_term_only_the_review_gives_counts_only_where_its_line_is_stated(self):
        with checks.judged_in(store.EXAMPLE_ROOT):
            items = aiusage.fact_items(self.cfg, store.EXAMPLE_ROOT)
            base = checks._read_sources(self.cfg)
            sources = base + "\n" + aiusage.source_text(items)
            for claim in ("Cut build times by 168 minutes across 9 product lines.", "Mentored 17 engineers on GitHub Copilot.",
                          "Shipped 412 firmware releases with Claude Code.", "Made 151 commits to the firmware."):
                with self.subTest(claim):
                    errors, _warnings = checks.check_text(claim, "answer", self.cfg, sources)
                    self.assertIn("AI usage review", " ".join(errors), errors)
            # A sentence that states the line, or cites it, may use its figures.
            stated = items[1]["text"]
            self.assertEqual(checks.check_text(stated, "answer", self.cfg, sources)[0], [])
            self.assertEqual(checks.check_text(f"As my history shows, I {stated[0].lower()}{stated[1:]}", "answer", self.cfg, sources)[0], [])
            cited = f"Committed with AI help: 168 commits. [#{aiusage.cite_id(items[1]['id'])}]"
            self.assertEqual(checks.check_text(cited, "answer", self.cfg, sources)[0], [])

    def test_the_guide_lists_every_term_and_links_both_pages(self):
        page = (support.CODE_ROOT / "docs" / "ai-usage.md").read_text(encoding="utf-8")
        listed = page.split("### The terms that ask for AI skills", 1)[1].split("\n## ", 1)[0]
        bullets = re.findall(r"^- `([^`]+)`", listed, re.M)
        self.assertEqual(bullets, list(dict.fromkeys(term[0] for term in aiusage.AI_TERMS)))
        index = (support.CODE_ROOT / "docs" / "README.md").read_text(encoding="utf-8")
        self.assertIn("(ai-usage.md)", index)
        self.assertIn("(inside-ai-usage.md)", index)
        self.assertIn("(inside-ai-usage.md)", (support.CODE_ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8"))

    def test_a_new_workspace_doesnt_take_the_examples_review(self):
        from pyrite import workspace
        with tempfile.TemporaryDirectory() as made:
            workspace._copy_example(Path(made) / "profile", "Sam Lee")
            self.assertTrue((Path(made) / "profile" / "facts.md").is_file())
            self.assertFalse((Path(made) / aiusage.FOLDER).exists())


class Examples497(Reviewed):
    """The fictional example's evidence, copied into a workspace of one's own with its profile, is never reviewed, and a
    review written from it is the example's, whatever its words."""

    def copy_examples(self, *names):
        for name in names:
            shutil.copy(store.EXAMPLE_ROOT / aiusage.FOLDER / name, self.root / aiusage.FOLDER / name)

    def test_the_examples_evidence_isnt_reviewed_in_a_workspace_of_ones_own(self):
        self.copy_examples(aiusage.EVIDENCE, aiusage.SEAL)
        self.assertIn("fictional example", aiusage.evidence_problem())
        self.assertIn("fictional example", tasks.not_ready(tasks.AI_USAGE))
        self.fake(review())
        with self.assertRaisesRegex(claude_code.ClaudeFailed, "fictional example"):
            self.run_review()
        self.assertEqual(self.prompts, [])

    def test_the_examples_evidence_with_its_marker_isnt_reviewed_even_resealed(self):
        path = self.root / aiusage.FOLDER / aiusage.EVIDENCE
        text = (store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.EVIDENCE).read_text(encoding="utf-8").replace("3,180", "3,181")
        path.write_bytes(text.encode("utf-8"))
        found = aiusage.read_seal()
        found["evidence"] = {aiusage.EVIDENCE: aiusage.seal.digest(text.encode("utf-8")), "figures": 13}
        aiusage._write_seal(found)
        self.assertIn("fictional example", aiusage.evidence_problem())

    def test_a_review_written_from_the_examples_evidence_is_the_examples(self):
        self.fake(review())
        self.run_review()
        self.assertEqual(aiusage.state(self.settings)["status"], "sealed")
        example = (store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.EVIDENCE).read_bytes()
        found = aiusage.read_seal()
        found["review"][aiusage.EVIDENCE] = aiusage.seal.digest(example)
        aiusage._write_seal(found)
        self.copy_examples(aiusage.EVIDENCE)
        found["evidence"][aiusage.EVIDENCE] = aiusage.seal.digest(example)
        aiusage._write_seal(found)
        now = aiusage.state(self.settings)
        self.assertEqual((now["status"], now["why"]), ("stale", aiusage.EXAMPLES))
        self.assertEqual(aiusage.fact_lines(self.settings), [])


class LineEndings497(Reviewed):
    """A checkout or a sync that writes \\r\\n, as git does on Windows with autocrlf, edits nothing, so it breaks no seal."""

    def test_crlf_line_endings_dont_break_either_seal(self):
        self.fake(review())
        self.run_review()
        for name in (aiusage.EVIDENCE, aiusage.REVIEW):
            path = self.root / aiusage.FOLDER / name
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertIsNone(aiusage.evidence_problem())
        self.assertEqual(aiusage.state(self.settings)["status"], "sealed")
        self.assertIsNone(aiusage.seal_warning())
        self.assertEqual(aiusage.fact_lines(self.settings), USED)

    def test_the_examples_files_are_checked_out_as_written(self):
        rules = (support.CODE_ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("example/profile/ai-usage/** -text", rules)


# ---------- #498: checking a stale review again, with no Claude ----------

class Stale498(Reviewed):
    """A sealed review whose evidence has been gathered again since, with one repository more, so it's out of date."""

    def setUp(self):
        super().setUp()
        self.fake(review())
        self.run_review()
        self.folder = self.root / aiusage.FOLDER
        aiusage.hide(self.line(GOOD["Working style"][0])["id"])
        aiusage.gather(self.settings, self.conn)  # Pyrite's record now has the review's own run.
        self.fake()  # Any Claude run from here fails the test.

    def line(self, text):
        return next(line for line in aiusage.state(self.settings)["lines"] if line["text"] == text)

    def theirs(self):
        """The two files a check must never touch, byte for byte."""
        return [(self.folder / name).read_bytes() for name in (aiusage.REVIEW, aiusage.HIDDEN)]

    def stricter(self):
        return {**self.settings, "guard": {**CFG["guard"], "forbidden": [*CFG["guard"]["forbidden"], "Copilot"]}}


class CheckAgain498(Stale498):
    def check(self, cfg=None):
        return aiusage_review.check_again(self.conn, cfg or self.settings)

    def test_a_review_whose_lines_all_still_pass_is_sealed_again_with_no_claude(self):
        before, stale = self.theirs(), aiusage.state(self.settings)
        self.assertEqual(stale["status"], "stale")
        self.assertTrue(stale["checkable"])
        found = self.check()
        self.assertEqual((found["sealed"], found["failed"]), (True, []))
        self.assertIn("All 6 lines still pass", found["said"])
        now = aiusage.state(self.settings)
        self.assertEqual((now["status"], now["why"], now["checkable"]), ("sealed", "", False))
        self.assertEqual(self.theirs(), before)
        self.assertEqual(aiusage.fact_lines(self.settings), USED)
        self.assertEqual(self.commands, [])
        self.assertEqual(now["written"], stale["written"])  # Written when it was, and checked now.
        self.assertTrue(now["checked"])

    def test_a_newer_checker_is_a_reason_of_its_own(self):
        self.check()
        with mock.patch.object(checks, "CHECKER_VERSION", "a newer one"):
            self.assertEqual(aiusage.state(self.settings)["status"], "stale")
            self.assertTrue(self.check()["sealed"])
            self.assertEqual(aiusage.state(self.settings)["status"], "sealed")

    def test_a_line_that_fails_is_named_and_the_review_stays_out_of_date(self):
        before, sealed = self.theirs(), (self.folder / aiusage.SEAL).read_bytes()
        found = self.check(self.stricter())
        self.assertFalse(found["sealed"])
        self.assertEqual({line["text"] for line in found["failed"]},
                         {GOOD["Strengths"][0], aiusage.plain_line(GOOD["Fact lines"][1])})
        for line in found["failed"]:
            self.assertTrue(line["errors"])
            self.assertIn(line["id"], {item["id"] for item in aiusage.state(self.settings)["lines"]})
        self.assertIn("2 of 6 lines no longer pass", found["said"])
        self.assertEqual((self.theirs(), (self.folder / aiusage.SEAL).read_bytes()), (before, sealed))
        self.assertEqual(aiusage.state(self.stricter())["status"], "stale")

    def test_a_figure_the_new_evidence_changed_fails_its_fact_line(self):
        git(self.records / "rig", "commit", "-q", "--allow-empty", "-m", "More\n\nCo-Authored-By: Claude <noreply@anthropic.com>",
            when="2026-07-01T12:00:00+00:00")
        aiusage.gather(self.settings, self.conn)
        found = self.check()
        self.assertEqual([line["text"] for line in found["failed"]], [USED[1]])

    def test_a_hidden_line_is_checked_too_since_showing_it_asks_nothing(self):
        aiusage.hide(self.line(GOOD["Strengths"][0])["id"])
        aiusage.hide(self.line(GOOD["Fact lines"][1])["id"])
        self.assertEqual(len(self.check(self.stricter())["failed"]), 2)

    def test_what_it_refuses(self):
        def broken():
            path = self.folder / aiusage.REVIEW
            path.write_text(path.read_text(encoding="utf-8").replace("Made 1 commit", "Made 2 commits"), encoding="utf-8")

        def evidence():
            path = self.folder / aiusage.EVIDENCE
            path.write_text(path.read_text(encoding="utf-8").replace("5 prompts", "50 prompts"), encoding="utf-8")

        cases = ((broken, "changed after Pyrite wrote it"), (evidence, "changed by hand"),
                 (lambda: (self.folder / aiusage.EVIDENCE).unlink(), "No evidence"),
                 (lambda: (self.folder / aiusage.REVIEW).unlink(), "no review"),
                 (lambda: shutil.copy(store.EXAMPLE_ROOT / aiusage.FOLDER / aiusage.EVIDENCE, self.folder), "fictional example"))
        kept = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        for change, said in cases:
            with self.subTest(said=said):
                change()
                seal = (self.folder / aiusage.SEAL).read_bytes()
                self.assertFalse(aiusage.state(self.settings)["checkable"])
                with self.assertRaisesRegex(ValueError, said):
                    self.check()
                self.assertEqual((self.folder / aiusage.SEAL).read_bytes(), seal)
                for name, data in kept.items():
                    (self.folder / name).write_bytes(data)
        with mock.patch.object(aiusage.store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            self.check()

    def test_a_sealed_review_has_nothing_to_check(self):
        self.check()
        sealed = (self.folder / aiusage.SEAL).read_bytes()
        self.assertIn("nothing to check", self.check()["said"])
        self.assertEqual((self.folder / aiusage.SEAL).read_bytes(), sealed)

    def test_it_waits_for_a_review_being_written(self):
        with mock.patch.object(tasks, "latest", return_value={tasks.AI_USAGE: {"state": "running"}}), \
                self.assertRaisesRegex(ValueError, "being written"):
            self.check()

    def test_doctor_and_the_section_say_theres_a_way_back_without_claude(self):
        self.assertIn("checked again", aiusage.state(self.settings)["why"])
        todo = next(todo for todo in support.WORKSPACE_TODOS(self.root, self.settings) if todo.get("step") == "ai_usage")
        self.assertIn("pyrite ai-usage check", todo["fix"])


class CommandLine498(Stale498):
    def command(self, *argv, cfg=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "load_config", return_value=cfg or self.settings), \
                mock.patch.object(cli, "_as_json", return_value=False):
            cli.main(list(argv))
        return out.getvalue()

    def test_check_seals_it_again(self):
        self.assertIn("sealed again", self.command("ai-usage", "check"))
        self.assertIn("The review is sealed", self.command("ai-usage"))

    def test_check_names_the_lines_that_fail_and_ends_as_a_failure(self):
        with self.assertRaises(SystemExit) as stopped:
            self.command("ai-usage", "check", cfg=self.stricter())
        self.assertIn(GOOD["Strengths"][0], str(stopped.exception))
        self.assertIn("Copilot", str(stopped.exception))


class Page498(Stale498, support.OnThePage):
    def test_check_again_is_offered_and_seals_it(self):
        def look(page, dialogs):
            page.locator("#profile button, main button", has_text="Check again").click()
            page.locator(".pill", has_text="Sealed").wait_for()
            return page.locator("#profile button, main button", has_text="Check again").count(), page.locator(".toast").all_inner_texts()
        left, toasts = self.on_page(look, "#profile/ai_usage", cfg=self.settings)
        self.assertEqual(left, 0)
        self.assertIn("All 6 lines still pass", " ".join(toasts))
        self.assertEqual(aiusage.state(self.settings)["status"], "sealed")

    def test_a_line_that_fails_is_named_beside_the_button_with_why(self):
        cfg = self.stricter()

        def look(page, dialogs):
            page.locator("#profile button, main button", has_text="Check again").click()
            page.locator(".ai-usage-failed").wait_for()
            return page.locator(".ai-usage-failed").inner_text(), page.locator("[aria-label='The review'] .pill").inner_text()
        said, pill = self.on_page(look, "#profile/ai_usage", cfg=cfg)
        self.assertIn(GOOD["Strengths"][0], said)
        self.assertIn("Copilot", said)
        self.assertIn("Out of date", pill)


if __name__ == "__main__":
    unittest.main()
