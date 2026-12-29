"""The offer to draft fact lines from a resume you just imported stays until you answer it (#550). It used to live only
in the page's memory, so a click to another tab or a reload lost it, and Import facts opened empty. Now saving the
import keeps it in the workspace: Profile shows it and To do lists it under Finish setup, and Import facts opens with
the resume's text in its box, until you choose Draft, Write by hand or Not now. Not now puts it away for good."""
import base64
import shutil
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG

from pyrite import pagestate, profile, resumeimport, server, store, tasks, workspace
from test_resume_import import MESSY, Tmp


class Offer(Tmp):
    def setUp(self):
        super().setUp()
        self.root = self.dir / "ws"
        workspace._make_blank(self.root / "profile", "Jordan Lee")
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(pagestate, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def fresh(self):
        shutil.rmtree(self.root / "profile")
        workspace._make_blank(self.root / "profile", "Jordan Lee")

    def imported(self, name="My resume.txt"):
        found = server._import_resume({"name": name, "data": base64.b64encode(MESSY.encode()).decode(),
                                       "based_on": profile.versions()})
        page = server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters",
                                     "reason": f"Imported from {name}",
                                     "imported": {"file": found["read"]["file"], "text": found["read"]["text"]}})
        return found, page

    def todo(self):
        conn = store.connect(self.dir / "t.db")
        self.addCleanup(conn.close)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}):
            state = server.build_state(conn, CFG)
        return [order for order in state["orders"] if "draft fact lines" in order["text"].lower()]

    def test_saving_the_import_keeps_the_offer_past_a_reload(self):
        found, page = self.imported()
        offer = {"file": "My resume.txt", "text": found["read"]["text"]}
        self.assertEqual(page["resume_offer"], offer)
        # A reload reads the page again from the server, and a new server reads it from the workspace.
        self.assertEqual(server._profile_page()["resume_offer"], offer)
        self.assertEqual(resumeimport.offer(), offer)
        # Kept outside profile/, so a run doesn't take it for a change to the fact bank.
        self.assertFalse(any("offer" in path.name for path in (self.root / "profile").iterdir()))

    def test_the_preview_says_once_what_it_fills_in(self):
        # #689: the sentence above the box says it, so a box of file words under it pushed Save these off the screen.
        found, _page = self.imported()
        self.assertIn("facts", found["changes"])
        self.assertEqual([note for note in found["notes"] if note.startswith("Fills in")], [])

    def test_to_do_lists_it_under_finish_setup(self):
        self.imported()
        items = self.todo()
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["kind"], items[0]["tab"]), ("Finish setup", "profile/import_facts"))
        self.assertIn("My resume.txt", items[0]["text"])

    def test_each_answer_puts_it_away_for_good(self):
        for answer in ("draft", "hand", "not_now"):
            with self.subTest(answer=answer):
                self.fresh()
                self.imported()
                page = server._resume_offer({"answer": answer})
                self.assertIsNone(page["resume_offer"])
                self.assertIsNone(server._profile_page()["resume_offer"])
                self.assertEqual(self.todo(), [])
                # Import facts stays where it was on Profile.
                self.assertIn("import_facts", [step["id"] for step in profile.STEPS])

    def test_a_save_that_fails_offers_nothing(self):
        found = server._import_resume({"name": "r.txt", "data": base64.b64encode(MESSY.encode()).decode(),
                                       "based_on": profile.versions()})
        with self.assertRaises(ValueError):
            server._save_profile({"changes": found["changes"], "based_on": {"resume": "stale"}, "step": "masters",
                                  "imported": {"file": "r.txt", "text": found["read"]["text"]}})
        self.assertIsNone(resumeimport.offer())

    def test_only_an_import_with_its_text_makes_one(self):
        for imported in (None, "text", {"file": "r.txt"}, {"file": "", "text": "x"}, {"file": "r.txt", "text": " "},
                         {"file": "r.txt", "text": 7}):
            with self.subTest(imported=imported):
                self.fresh()
                found = server._import_resume({"name": "r.txt", "data": base64.b64encode(MESSY.encode()).decode(),
                                               "based_on": profile.versions()})
                server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters",
                                      **({"imported": imported} if imported is not None else {})})
                self.assertIsNone(resumeimport.offer())

    def test_a_name_is_cut_and_text_held_to_size(self):
        resumeimport.keep_offer("x" * 500 + ".txt", "Line\x00 one\n" + "y" * 300_000)
        offer = resumeimport.offer()
        self.assertLessEqual(len(offer["file"]), 120)
        self.assertLessEqual(len(offer["text"]), resumeimport.OFFER_MAX)
        self.assertNotIn("\x00", offer["text"])

    def test_a_broken_file_is_no_offer(self):
        path = self.root / resumeimport.OFFER
        path.parent.mkdir(parents=True, exist_ok=True)
        for broken in ("not json", "[]", '{"file": 1, "text": "x"}'):
            path.write_text(broken, encoding="utf-8")
            self.assertIsNone(resumeimport.offer())

    def test_an_unknown_answer_is_refused(self):
        self.imported()
        with self.assertRaises(ValueError):
            server._resume_offer({"answer": "maybe"})
        self.assertIsNotNone(resumeimport.offer())

    def test_the_demo_has_none(self):
        with mock.patch.object(store, "IS_EXAMPLE", True):
            self.assertIsNone(resumeimport.offer())
            with self.assertRaises(ValueError):
                server._resume_offer({"answer": "not_now"})


class OnThePage(unittest.TestCase):
    def test_the_page_reads_the_offer_from_the_server(self):
        script = (server.STATIC / "profile.js").read_text(encoding="utf-8")
        self.assertNotIn("profileJustImported", script)
        self.assertIn("resume_offer", script)
        self.assertIn("/api/profile/resume-offer", script)
        save = script[script.index("const body = { changes: found.changes"):]
        self.assertIn("imported:", save[:400])

    def test_import_facts_opens_with_the_resume_in_its_box(self):
        script = (server.STATIC / "profile" / "import_facts.js").read_text(encoding="utf-8")
        self.assertIn("ctx.data.resume_offer", script)

    def test_the_offer_holds_until_lines_are_drafted_from_its_text(self):
        """Opening Import facts from the offer answers nothing, and Draft facts from this answers it only once Claude's
        lines are back, and only for the offer's own text: a failed run, or other text in the box, leaves it standing
        (r4 adversarial 5, QA 7)."""
        profile_js = (server.STATIC / "profile.js").read_text(encoding="utf-8")
        offer = profile_js[profile_js.index("function profileImportedOffer("):]
        offer = offer[:offer.index("\n}\n")]
        self.assertNotIn('go("draft"', offer)
        ask = profile_js[profile_js.index("async function profileAskForFacts("):]
        ask = ask[:ask.index("\n}\n")]
        self.assertIn("return drafted", ask)
        script = (server.STATIC / "profile" / "import_facts.js").read_text(encoding="utf-8")
        draft = script[script.index("const draft = "):]
        draft = draft[:draft.index("\n    };\n")]
        self.assertLess(draft.index("await ask("), draft.index("/api/profile/resume-offer"))
        self.assertIn("text === offer.text", draft)

    def test_not_now_says_so_and_keeps_focus_on_the_page(self):
        profile_js = (server.STATIC / "profile.js").read_text(encoding="utf-8")
        offer = profile_js[profile_js.index("function profileImportedOffer("):]
        offer = offer[:offer.index("\n}\n")]
        self.assertIn("announce(", offer)
        self.assertIn(".focus()", offer)


if __name__ == "__main__":
    unittest.main()
