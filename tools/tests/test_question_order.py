"""Every Claude question leads with the estimate (#574). The number is what you decide on every time, and the full list
of what a run sends is read once, so each question opens with the question and the estimate, with any limit that would
stop the run, and says what it sends after that in one short sentence, plus any note that's true only now and a pointer
to Help's full list. Help keeps the full list. Tailor these now goes by the drafting part of the last run when it has
none of its own."""
import json
import re
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG

from pyrite import sends, server, spend, store, tasks
from test_call_limits import Calls, limited
from test_job_panel import node
from test_spend import Spend, limits

QUESTION_FILES = [server.STATIC / "app.js", *sorted((server.STATIC / "stages").glob("*.js")),
                  *sorted((server.STATIC / "profile").glob("*.js")), server.STATIC / "profile.js"]


class Lead(Spend):
    """The estimate's sentences come apart: `lead` opens the question, `more` follows what the run does."""

    def test_the_estimate_leads_and_the_history_follows(self):
        found = self.said("claude", judge=6)
        self.assertEqual(found["lead"], "About 6 to 26 Claude calls: 6 postings to judge, up to 5 drafts at up to 4 calls each.")
        self.assertTrue(found["more"].startswith("No earlier run to go by."), found["more"])
        self.assertTrue(found["more"].endswith("unless you set a limit under Settings › Daily run."), found["more"])
        self.assertEqual(found["said"], f"{found['lead']} {found['more']}")

    def test_a_one_job_run_leads_with_its_range(self):
        found = self.said("refresh")
        self.assertEqual(found["lead"], f"About 1 to 4 Claude calls: {spend.ACTIONS['refresh'].how}.")
        # The week in one sentence: the rest of what's known is under Claude usage (#608).
        self.assertEqual(found["more"], "No Claude calls in the last 7 days.")
        self.call("refresh", 60)
        self.assertRegex(self.said("refresh")["more"], r"^In the last 7 days: 1 Claude call, [^.]+\.$")

    def test_nothing_waiting_leads_with_that(self):
        self.assertEqual(self.said("claude")["lead"], "Nothing is waiting, so it should make no Claude calls.")


class LimitLeads(Calls):
    """A limit that would stop the run is part of the estimate, in the first two sentences; one that wouldn't, isn't."""

    def runs(self, cfg, **counts):
        return spend.estimates(self.conn, cfg, **counts)["runs"]

    def test_a_limit_that_cuts_the_run_short_leads(self):
        found = self.runs(limited(per_run=5), judge=6)[tasks.CLAUDE]
        self.assertIn("Your limit stops it at 5 Claude calls", found["lead"])
        self.assertNotIn("stops it at", found["more"])
        self.assertEqual(len(re.findall(r"[.!?](?:\s|$)", found["lead"])), 2)

    def test_a_week_at_its_limit_leads(self):
        self.earlier_calls(4)
        found = self.runs(limited(per_week=4), judge=6)[tasks.CLAUDE]
        self.assertIn("so it would make none", found["lead"])

    def test_a_limit_with_room_to_spare_follows(self):
        found = self.runs(limited(per_run=50), judge=6)[tasks.CLAUDE]
        self.assertNotIn("limit", found["lead"])
        self.assertIn("within your limit", found["more"])


class TailorHistory(Spend):
    """Tailor these now goes by its own last run, or else the drafting part of the last daily run."""

    def test_with_neither_it_says_its_own_name(self):
        self.assertIn("No earlier Tailor these now to go by.", self.said("tailor", batch=2)["more"])
        self.assertNotIn("No earlier run to go by.", self.said("tailor", batch=2)["said"])

    def test_a_daily_run_that_drafted_counts_only_its_drafting(self):
        self.task(tasks.CLAUDE, 600, 60)
        for ago in (500, 400):
            self.call("triage", ago)
        for ago in (300, 200, 100):
            self.call("tailor", ago)
        found = self.said("tailor", batch=2)
        self.assertEqual(found["last"]["runs"], 3)
        self.assertIn("The last run's drafting: 3 Claude calls", found["more"])

    def test_its_own_later_run_comes_first(self):
        self.task(tasks.CLAUDE, 900, 700)
        self.call("tailor", 800)
        self.task(tasks.TAILOR, 300, 60)
        for ago in (250, 150):
            self.call("tailor", ago)
        found = self.said("tailor", batch=2)
        self.assertEqual(found["last"]["runs"], 2)
        self.assertIn("Last time: 2 Claude calls", found["more"])

    def test_a_daily_run_that_only_judged_gives_nothing_to_go_by(self):
        self.task(tasks.CLAUDE, 600, 60)
        self.call("triage", 500)
        self.assertIn("No earlier Tailor these now to go by.", self.said("tailor", batch=2)["more"])


class Brief(unittest.TestCase):
    """What a run sends, in one short sentence for its question; Help and the lines beside buttons keep the full list."""

    def test_the_daily_runs_is_one_short_sentence(self):
        said = sends.brief(CFG, Path("/nowhere"))
        for key in sends.BRIEF:
            with self.subTest(key=key):
                self.assertTrue(said[key].startswith(sends.LEAD), said[key])
                self.assertLessEqual(len(said[key].split()), 40, said[key])
                self.assertEqual(said[key].count(". "), 0, said[key])
        self.assertIn("your fact bank, run notes and how your recent applications went", said[tasks.CLAUDE])

    def test_it_names_nothing_the_full_list_doesnt(self):
        for key, words in sends.BRIEF.items():
            for part in ("fact bank", "run notes", "recent applications went", "drafts so far", "the posting", "resume", "cover letter", "notes",
                         "earlier interview rounds", "questions you pasted", "line you typed"):
                if part in words:
                    with self.subTest(key=key, part=part):
                        self.assertIn(part, sends.SENDS[key])
            self.assertTrue(words.endswith("and more"), words)

    def test_every_other_run_keeps_its_own_full_sentence(self):
        full, brief = sends.view(CFG, Path("/nowhere")), sends.brief(CFG, Path("/nowhere"))
        self.assertEqual(set(full), set(brief))
        for key in set(full) - set(sends.BRIEF):
            self.assertEqual(brief[key], full[key])

    def test_notes_true_only_now_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            said = sends.brief(CFG, root)[tasks.CLAUDE]
        self.assertIn("git branch", said)
        on = {**CFG, "skills": {**CFG.get("skills", {}), "research": True}}
        self.assertIn(sends.SKILLS, sends.brief(on, Path("/nowhere"))[tasks.CLAUDE])

    def test_help_keeps_the_full_list(self):
        page = " ".join((store.CODE_ROOT / "docs" / f"{sends.PAGE}.md").read_text(encoding="utf-8").split())
        self.assertIn(sends.JUDGE[0].upper() + sends.JUDGE[1:], page)

    def test_the_state_and_the_judge_item_carry_it(self):
        conn = store.connect(Path(self.enterContext(tempfile.TemporaryDirectory())) / "t.db")
        self.addCleanup(conn.close)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}):
            ts = store.now()
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, "
                         "status_changed_at, description) VALUES ('greenhouse:acme', '1', 'Acme', 'Firmware Engineer', ?, ?, "
                         "'new', ?, 'Firmware for motor drives.')", (ts, ts, ts))
            state = server.build_state(conn, limits())
        self.assertEqual(state["sends_brief"], sends.brief(limits(), store.ROOT))
        judge = next(o for o in state["orders"] if o["kind"] == "Judge")
        self.assertIn(sends.BRIEF[tasks.CLAUDE], judge["detail"])
        # Its question no longer lists all of it, so the item points at the page that does.
        self.assertNotIn("its question lists all of it", judge["detail"])
        self.assertIn(sends.TITLE, judge["detail"])


class OneJobQuestions(Spend):
    """The questions about one job, read whole (#608): the question and its estimate, what's kept in one sentence, the last
    7 days in one, then what's sent. Refresh cover letter's ran to about 200 words before that."""
    STAGES = {name: (server.STATIC / "stages" / f"{name}.js").read_text(encoding="utf-8") for name in ("replied", "interviewing", "tailoring")}

    def asked(self, call: str, **job) -> list[str]:
        """The paragraphs of the question `call` puts."""
        for _ in range(3):
            self.call("tailor", 60)
        self.task(tasks.CLAUDE, began=90, ended=30)
        runs = spend.estimates(self.conn, CFG)["runs"]
        state = {"spend": {"runs": runs}, "sends": sends.view(CFG, Path("/nowhere")), "sends_brief": sends.brief(CFG, Path("/nowhere")), "jobs": []}
        said = node(["SENDS_PAGE", "spendLead", "spendSaid", "sendsSaid", "REWRITES", "rewriteWaits", "editsLost", "startRefresh", "startPrep"],
                    f"((state, job) => {{ globalThis.state = state; globalThis.window = {{ confirm: (text) => {{ globalThis.said = text; }} }}; "
                    f"{call}; return globalThis.said; }})({json.dumps(state)}, {json.dumps({'status': 'ready', **job})})")
        return said.split("\n\n")

    def check(self, paragraphs: list[str], lead: str) -> None:
        self.assertTrue(paragraphs[0].startswith(lead), paragraphs[0])
        self.assertIn("? About 1 to ", paragraphs[0])
        kept, week, sent = paragraphs[-3:]
        for one in (kept, week):
            self.assertEqual(len(re.findall(r"[.!?](?:\s|$)", one)), 1, one)
        self.assertTrue(week.startswith("In the last 7 days: "), week)
        self.assertTrue(sent.startswith(sends.LEAD), sent)
        self.assertTrue(sent.endswith("Help › What leaves this computer has the full list."), sent)
        self.assertLessEqual(len(" ".join(paragraphs[:-1]).split()), 85)
        self.assertLessEqual(len(sent.split()), 45, sent)

    def test_a_rewrite(self):
        for which, file in (("resume", "resume.previous.md"), ("letter", "cover-letter.previous.md"), ("again", "cover-letter.previous.md")):
            with self.subTest(which):
                found = self.asked(f"startRefresh(job, '{which}')")
                self.check(found, "Have Claude ")
                self.assertEqual(len(found), 4)
                self.assertIn("only if it passes the assay", found[1])
                self.assertIn(file, found[1])

    def test_what_only_this_draft_needs_said_stays(self):
        found = self.asked("startRefresh(job, 'letter', { value: 'Lead with the test rig' })", hand_edited=True)
        self.assertEqual(found[1], "Your line for it: “Lead with the test rig”")
        self.assertIn("your edits won't be kept", found[2])
        self.check([found[0], *found[3:]], "Have Claude ")
        found = self.asked("startRefresh(job, 'letter')", resume_blocks=True)
        self.assertTrue(found[0].startswith("The resume is blocked"))
        self.check(found[1:], "Have Claude rewrite the cover letter anyway?")

    def test_the_prep_brief(self):
        self.assertIn("kept only if it passes the assay.", self.asked("startPrep(job)")[1])
        self.check(self.asked("startPrep(job)", prep_file="prep.md"), "Have Claude write an interview prep brief")

    def test_the_same_questions_elsewhere_and_draft_answers_have_the_same_middle(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        for name, text in {"app": app, **self.STAGES}.items():
            for found in re.finditer(r'spendLead\((?:kind\.spend|"prep"|"answers")\)[^`]*`', text):
                with self.subTest(name, found=found.group(0)[:60]):
                    self.assertNotIn("uses your Claude plan", found.group(0))
                    self.assertRegex(found.group(0), r"\\n\\n(?:[^.`]+\.|\$\{(?:kind\.)?kept\})\$\{spendSaid")


class OnThePage(unittest.TestCase):
    """Each question in the page's scripts: the estimate right after the question, then what it does, then the rest of
    the estimate, then what it sends."""

    def test_the_estimate_comes_before_the_sends_sentence_in_each_question(self):
        seen = 0
        for path in QUESTION_FILES:
            text = path.read_text(encoding="utf-8")
            for found in re.finditer(r"sendsSaid\(([^)]+)\)", text):
                if text[:found.start()].rstrip().endswith("function"):
                    continue
                seen += 1
                key = found.group(1)
                before = text[max(0, found.start() - 600):found.start()]
                with self.subTest(file=path.name, key=key):
                    self.assertIn(f"spendLead({key})", before)
                    self.assertTrue(before.rstrip("${}` +").endswith(f"spendSaid({key})"), before[-80:])
                    # The lead sits on the question's first line, before its first paragraph break.
                    lead = before.rindex(f"spendLead({key})")
                    self.assertIn("\\n\\n", before[lead:])
        self.assertGreaterEqual(seen, 7)

    def test_the_sends_sentence_points_at_the_full_list(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        said = app[app.index("function sendsSaid("):]
        said = said[:said.index("\n}\n")]
        self.assertIn("sends_brief", said)
        self.assertIn("has the full list", said)


if __name__ == "__main__":
    unittest.main()
