"""What each Claude run sends to Anthropic, said before it starts (#542). Every question that starts a Claude run, and the
line beside every button that starts one without asking, names what goes, and Help's "What leaves this computer" page
says the same words. Each sentence is held to the prompt the run really builds: a file the prompt carries is named, and
a file it doesn't carry isn't."""
import re
import tempfile
import unittest
import unittest.mock as mock
from datetime import UTC, datetime
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, MODEL, ClaudeRun, page_scripts

from pyrite import answers, daily, generic, guide, mailtext, options, outreach, pagestate, prep, refresh, sends, server, spend, store, tasks

PAGE = store.CODE_ROOT / "docs" / f"{sends.PAGE}.md"


def mark(name: str) -> str:
    return f"SENTINEL-{name.upper().replace('/', '-').replace('.', '-')}"


class Words(unittest.TestCase):
    def test_every_claude_button_says_what_it_sends(self):
        said = sends.view(CFG, Path("/nowhere"))
        for key in (tasks.CLAUDE, tasks.TAILOR, *spend.ACTIONS):
            with self.subTest(key=key):
                self.assertTrue(said[key].startswith("Sends to Anthropic, through Claude Code: "), said[key])
                self.assertTrue(said[key].endswith("."), said[key])

    def test_it_names_who_the_run_really_goes_to(self):
        """Every button said Anthropic, also with Claude Code pointed at another service."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        clean = {name: "" for name in (sends.BASE_URL, *sends.CLOUDS)}
        for env, who in (({}, "Anthropic"), ({"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}, "Anthropic"),
                         ({"ANTHROPIC_BASE_URL": "https://someone:secret@models.contoso.example:8443/v1"}, "models.contoso.example:8443"),
                         ({"ANTHROPIC_BASE_URL": "http://localhost:4000"}, "localhost:4000"), ({"ANTHROPIC_BASE_URL": "nonsense"}, "the address in ANTHROPIC_BASE_URL"),
                         ({"ANTHROPIC_BASE_URL": "https://[broken"}, "the address in ANTHROPIC_BASE_URL"),
                         ({"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BASE_URL": "https://models.contoso.example"}, "Amazon Bedrock"),
                         ({"CLAUDE_CODE_USE_VERTEX": "true"}, "Google Vertex AI"), ({"CLAUDE_CODE_USE_FOUNDRY": "1"}, "Microsoft Foundry"),
                         ({"CLAUDE_CODE_USE_BEDROCK": "0"}, "Anthropic")):
            with self.subTest(env), mock.patch.dict("os.environ", {**clean, **env}):
                for said in (*sends.view(TheMailCheck.GMAIL, root).values(), *sends.brief(CFG, root).values(), pagestate.judge_sends()):
                    self.assertTrue(said.startswith(f"Sends to {who}, through Claude Code: "), said)
                    self.assertEqual("Anthropic" in said, who == "Anthropic", said)

    def test_the_workspaces_own_claude_settings_count_for_a_run_that_starts_there(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / ".claude" / "settings.json"
        path.parent.mkdir()
        with mock.patch.dict("os.environ", {name: "" for name in (sends.BASE_URL, *sends.CLOUDS)}):
            for text, who in (('{"env": {"CLAUDE_CODE_USE_VERTEX": "1"}}', "Google Vertex AI"), ('{"env": {"CLAUDE_CODE_USE_VERTEX": 1}}', "Google Vertex AI"),
                              ("{", "Anthropic"), ('{"env": []}', "Anthropic"), ("[]", "Anthropic")):
                with self.subTest(text):
                    path.write_text(text, encoding="utf-8")
                    said = sends.view(CFG, root)
                    self.assertTrue(said[tasks.TAILOR].startswith(f"Sends to {who},"), said[tasks.TAILOR])
                    self.assertTrue(said["culture"].startswith("Sends to Anthropic,"), "it starts in an empty folder")

    def test_the_help_page_says_the_same_words(self):
        page = PAGE.read_text(encoding="utf-8")
        flat = " ".join(page.split())
        for key, words in sends.SENDS.items():
            with self.subTest(key=key):
                self.assertIn(words[0].upper() + words[1:], flat)
        self.assertIn(sends.SKILLS, flat)
        self.assertIn(sends.WEB, flat)
        self.assertEqual(guide.page(sends.PAGE)["title"], sends.TITLE)
        self.assertIn(f"]({sends.PAGE}.md)", (store.CODE_ROOT / "docs" / "README.md").read_text(encoding="utf-8"))

    def test_privacy_md_points_at_the_page(self):
        self.assertIn(f"docs/{sends.PAGE}.md", (store.CODE_ROOT / "PRIVACY.md").read_text(encoding="utf-8"))

    def test_the_guide_and_settings_say_what_is_kept_of_your_mail_and_for_how_long(self):
        # The start of a match's text is kept too (mailtext.excerpt), which both named as only a sender, subject and date.
        page = (store.CODE_ROOT / "docs" / "privacy.md").read_text(encoding="utf-8").splitlines()
        kept = f"for {mailtext.KEEP_DAYS} days"
        database = next(line for line in page if line.startswith("- `data/pyrite.db`"))
        self.assertIn(f"the sender, subject and date of matching mail, and the start of its text {kept}", database)
        self.assertIn(f"Pyrite stores only the sender, subject and date, and {kept} the start of the text, of mail that looks like a reply",
                      next(line for line in page if line.startswith("Recruiter and employer mail")))
        mail = next(section for section in options.SECTIONS if section["id"] == "mail")
        self.assertIn(f"to spot replies to your applications, and keeps the start of a match's text {kept}.", mail["intro"])

    def test_a_web_search_says_where_its_searches_go_and_nothing_of_the_workspace(self):
        said = sends.view(CFG, Path("/nowhere"))
        for key in ("outlook", "culture", "localtax", "worksearch"):
            with self.subTest(key=key):
                self.assertIn(sends.WEB, said[key])
                self.assertNotIn("workspace", said[key])

    def test_the_skill_look_up_is_said_only_when_its_on(self):
        off = sends.view({**CFG, "skills": {"research": False}}, Path("/nowhere"))[tasks.CLAUDE]
        on = sends.view({**CFG, "skills": {"research": True}}, Path("/nowhere"))[tasks.CLAUDE]
        self.assertNotIn(sends.SKILLS, off)
        self.assertIn(sends.SKILLS, on)


class TheMailCheck(ClaudeRun):
    """Check boards now, and the morning pan, run Claude Code on your mail when Gmail is the source, so they say what
    that sends, and the page says it too (round 3's adversarial review, 3a)."""

    GMAIL = {**CFG, "inbox": {**CFG.get("inbox", {}), "source": "gmail"}}

    def test_said_only_when_gmail_is_on(self):
        self.assertNotIn("mail", sends.view({**CFG, "inbox": {"source": "imap"}}, Path("/nowhere")))
        said = sends.view(self.GMAIL, Path("/nowhere"))["mail"]
        self.assertTrue(said.startswith("Sends to Anthropic, through Claude Code: "), said)
        self.assertIn("Gmail", said)

    def test_held_to_the_prompt(self):
        from pyrite import mail
        text = mail.prompt({"COMPANY-MARK": {"company-mark.example"}}, mail.search_query(datetime.now(UTC)))
        self.assertIn("COMPANY-MARK", text)
        self.assertIn("company-mark.example", text)
        self.assertIn("the names of the companies you've applied to", sends.SENDS["mail"])
        self.assertIn("mail domains", sends.SENDS["mail"])
        # It starts in the workspace, so it says what Claude Code picks up there.
        self.assertIn("mail", sends.IN_WORKSPACE)

    def test_the_status_pop_up_says_it_beside_check_boards_now(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('sendsLine("mail")', app)
        self.assertIn('id="sweep-sends"', (server.STATIC / "index.html").read_text(encoding="utf-8"))

    def test_the_guide_no_longer_says_the_board_check_uses_no_ai(self):
        page = (store.CODE_ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
        line = next(line for line in page.splitlines() if line.startswith("- **Check boards now**"))
        self.assertNotIn("It uses no AI.", line)
        self.assertIn("Gmail", line)


class EveryContact(unittest.TestCase):
    """The page claims to list each outside contact, so it lists the ones that aren't Claude runs too (round 3's
    adversarial review, 3b and 3c)."""

    def test_a_link_you_add_and_the_census_place_list_are_listed(self):
        page = " ".join(PAGE.read_text(encoding="utf-8").split())
        self.assertIn("Adding a posting by its link", page)
        self.assertIn("The site the link points to", page)
        self.assertIn("Census Bureau's list of places", page)

    def test_init_is_said_as_it_is(self):
        page = " ".join(PAGE.read_text(encoding="utf-8").split())
        self.assertNotIn("Making a workspace asks which you want", page)
        self.assertIn("The dashboard's Make your workspace asks", page)


class Workspace(unittest.TestCase):
    """A run that starts in the workspace also carries what Claude Code picks up there by itself."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_nothing_more_when_theres_nothing_to_pick_up(self):
        said = sends.view(CFG, self.root)
        self.assertNotIn("Claude Code also", said[tasks.CLAUDE])

    def test_a_git_repository_says_its_branch_files_and_commits_go_too(self):
        (self.root / ".git").mkdir()
        said = sends.view(CFG, self.root)
        for key in (tasks.CLAUDE, tasks.TAILOR, "refresh", "prep", "answers", "generic"):
            with self.subTest(key=key):
                self.assertIn("git branch, which files changed and its last few commit messages", said[key])
        for key in ("outlook", "culture", "localtax", "worksearch", "fact_import", "fact_interview", "ai_usage", "note"):
            with self.subTest(key=key):
                self.assertNotIn("Claude Code also", said[key])  # These start in an empty folder of their own.

    def test_a_workspace_inside_a_repository_counts_too(self):
        (self.root / ".git").mkdir()
        inner = self.root / "search"
        inner.mkdir()
        self.assertIn("commit messages", sends.view(CFG, inner)[tasks.CLAUDE])

    def test_a_claude_md_in_the_workspace_is_named(self):
        (self.root / "CLAUDE.md").write_text("Notes.", encoding="utf-8")
        self.assertIn("your workspace's CLAUDE.md", sends.view(CFG, self.root)["refresh"])


# What a prompt may carry, by the file it comes from, and the words the run's sentence names it by.
FILES = (
    ("profile/facts.md", "fact bank"),
    ("profile/run-notes.md", "run notes"),
    ("profile/approved-terms.txt", "approved terms"),
    (f"applications/{MODEL.name}/resume.md", "model documents"),
    ("applications/acme/posting.md", "posting"),
    ("applications/acme/resume.md", "this job's"),
)


class HeldToThePrompt(ClaudeRun):
    """Each run's prompt, built from a workspace whose every file carries a mark of its own."""

    def setUp(self):
        super().setUp()
        for path, _words in FILES:
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            before = file.read_text(encoding="utf-8") if file.exists() else ""
            file.write_text(before + f"\n{mark(path)}\n", encoding="utf-8")
        self.job_row = store.get_job(self.conn, self.job)

    def held(self, text: str, said: str, skip: tuple[str, ...] = ()):
        for path, words in FILES:
            if path in skip:
                continue
            with self.subTest(path=path):
                self.assertEqual(words in said, mark(path) in text, f"{path}: {said}")

    def test_judging(self):
        text = daily.triage_prompt(self.job_row)
        # The posting a run judges comes from the database, not posting.md, which a new posting has no folder for yet.
        self.held(text, sends.JUDGE, skip=("applications/acme/posting.md",))
        self.assertIn("posting", sends.JUDGE)
        self.assertIn("how your recent applications went", sends.JUDGE)
        # Pyrite's own markings go with it: whether it's near you and whether that employer turned you down.
        marked = daily.triage_prompt(self.job_row, {"rare": True, "rare_reason": "RARE-MARK", "turned_down": True,
                                                    "turned_down_reason": "TURNED-MARK"})
        self.assertIn("RARE-MARK", marked)
        self.assertIn("TURNED-MARK", marked)
        self.assertIn("rare near you", sends.JUDGE)
        self.assertIn("turned you down before", sends.JUDGE)

    def test_drafting(self):
        self.held(daily.tailor_prompt(self.job_row, self.rel, CFG), sends.DRAFT)

    def test_each_refresh(self):
        for which, key in ((refresh.RESUME_KIND, "refresh"), (refresh.LETTER_KIND, "refresh_letter")):
            with self.subTest(which=which):
                self.held(refresh.prompt(self.job_row, self.rel, which=which, cfg=CFG), sends.SENDS[key])

    def test_draft_again_is_given_no_draft_until_it_retries(self):
        first = refresh.prompt(self.job_row, self.rel, which=refresh.AGAIN_KIND, cfg=CFG)
        self.held(first, sends.SENDS["redraft"], skip=("applications/acme/resume.md",))
        self.assertNotIn(mark("applications/acme/resume.md"), first)
        self.assertIn("as it retries", sends.SENDS["redraft"])

    def test_interview_prep(self):
        text = prep.prompt(self.job_row, self.rel, rounds="ROUNDS-MARK")
        self.held(text, sends.SENDS["prep"])
        self.assertIn("ROUNDS-MARK", text)
        self.assertIn("your notes from earlier interview rounds", sends.SENDS["prep"])

    def test_draft_answers(self):
        text = answers.prompt(self.job_row, self.rel, [(1, {"question": "QUESTION-MARK"})], {}, CFG)
        self.held(text, sends.SENDS["answers"])
        self.assertIn("QUESTION-MARK", text)
        self.assertIn("the questions you pasted", sends.SENDS["answers"])

    def test_a_note(self):
        from pyrite import interviews
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        interviews.add_person(self.conn, self.job, {"name": "Person Mark", "role": "recruiter", "email": "mark@example.com"})
        interviews.add_round(self.conn, self.job, {"at": "2020-01-02", "kind": "panel", "with_whom": "Panel Mark", "notes": "NOTES-MARK"})
        store.log_outreach(self.conn, self.job, "", "Sent Mark", "SENT-MARK")
        job = store.get_job(self.conn, self.job)
        said = sends.SENDS["note"]
        bank = outreach.facts("## Work\n- Built the FACT-MARK in C\n\n## Do not use\n- SECRET-MARK\n")
        text = outreach.prompt(job, bank)
        self.held(text, said, skip=("profile/facts.md", "applications/acme/posting.md"))  # Each read from the record, below.
        for words, carried in (("the posting", job["description"]), ("your fact bank's lines about your work", "Built the FACT-MARK in C")):
            with self.subTest(words=words):
                self.assertIn(words, said)
                self.assertIn(carried, text)
        self.assertIn("Nothing you recorded on the job goes", said)
        for private in ("Person Mark", "Panel Mark", "NOTES-MARK", "SENT-MARK", "SECRET-MARK", "mark@example.com"):
            self.assertNotIn(private, text)

    def test_a_generic_resume(self):
        rel = f"{generic.FOLDER}/one"
        (self.root / rel).mkdir(parents=True)
        with mock.patch.object(store, "ROOT", self.root):
            text = generic.prompt(rel, None, cfg=CFG)
        # No posting and no job: its own folder's drafts are the only ones.
        self.held(text, sends.SENDS["generic"], skip=("applications/acme/posting.md", "applications/acme/resume.md"))
        self.assertNotIn("posting", sends.SENDS["generic"].split("your AI usage review")[0])


class OnThePage(unittest.TestCase):
    def test_the_state_carries_the_sentences(self):
        conn = store.connect(Path(self.enterContext(tempfile.TemporaryDirectory())) / "t.db")
        self.addCleanup(conn.close)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}):
            ts = store.now()
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, "
                         "status_changed_at, description) VALUES ('greenhouse:acme', '1', 'Acme', 'Firmware Engineer', ?, ?, "
                         "'new', ?, 'Firmware for motor drives.')", (ts, ts, ts))
            state = server.build_state(conn, CFG)
        self.assertEqual(set(state["sends"]), set(sends.view(CFG, store.ROOT)))
        # The Judge item says it too, in short, since its button asks with the whole of it.
        judge = next(o for o in state["orders"] if o["kind"] == "Judge")
        self.assertIn(pagestate.judge_sends(), judge["detail"])
        self.assertIn("fact bank, run notes", pagestate.judge_sends())

    def test_every_question_that_spends_also_says_what_it_sends(self):
        # Wherever a question carries a run's estimate, it carries what that run sends, after it (#574).
        seen = 0
        for name, text in page_scripts().items():
            for found in re.finditer(r"spendSaid\(([^)]+)\)", text):
                if text[:found.start()].rstrip().endswith("function"):
                    continue
                seen += 1
                with self.subTest(file=name, key=found.group(1)):
                    self.assertIn(f"sendsSaid({found.group(1)})", text[found.end():found.end() + 40])
        self.assertGreaterEqual(seen, 7)

    def test_every_button_that_asks_nothing_says_what_it_sends_beside_it(self):
        for name, text in page_scripts().items():
            for found in re.finditer(r"spendShort\(([^)]+)\)", text):
                if text[:found.start()].rstrip().endswith("function"):
                    continue
                with self.subTest(file=name, key=found.group(1)):
                    near = text[found.start() - 300:found.end() + 300]
                    self.assertIn(f"sendsLine({found.group(1)})", near)

    def test_settings_claude_links_to_the_page(self):
        from pyrite import options
        claude = next(section for section in options.SECTIONS if section["id"] == "claude")
        self.assertTrue(any(f"docs/{sends.PAGE}.md" in note for note in claude.get("notes", ())))


if __name__ == "__main__":
    unittest.main()

