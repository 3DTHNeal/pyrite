"""The first run in a new workspace, in the browser: To do says what happens next, Where you'll work offers your town,
Roles you want takes skills in plain words, and Setup done names what makes Pyrite run by itself."""
import base64
import itertools
import re
import shutil
import tempfile
import threading
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import doctor, factsuggest, pagestate, postings, profile, score, server, steps, store, tomledit, update, workspace
from pyrite.sections import companies

# A resume headed with another form of the workspace's name, and a role with no place.
CV = """Jordan A. Lee
Springfield, IL | jordan.lee@example.com

EXPERIENCE
Northfield University
Postdoctoral Researcher, Robot Perception Lab    2023 - Present
- Built a state estimator for field robots.
- Wrote the lab's calibration tool.

Westbrook Labs | Westbrook, IL
Research Engineer    2018 - 2023
- Ran the motion capture room.

EDUCATION
PhD, Electrical Engineering, Westbrook University, 2023
"""


UPDATE_STATE = server.update_state


class FirstRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "ws"
        workspace._make_blank(self.root / "profile", "Jordan Lee")
        workspace._start_setup(self.root)
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server, "ROOT", self.root),
                        mock.patch.object(pagestate, "IS_EXAMPLE", False), mock.patch.object(pagestate, "ROOT", self.root),
                        mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
                        mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db"),
                        mock.patch.object(doctor, "mail_check", return_value={"ok": None, "what": "Reply detection isn't set up", "fix": ""}),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.root / "data").mkdir(exist_ok=True)
        store.connect(self.root / "data" / "pyrite.db").close()

    def facts(self, old, new):
        # A Windows checkout writes the blank files with \r\n, so the lines are matched in the file's own endings.
        text = profile.read("facts")
        eol = "\r\n" if "\r\n" in text else "\n"
        old, new = old.replace("\n", eol), new.replace("\n", eol)
        self.assertIn(old, text)
        profile.write({"facts": text.replace(old, new, 1)}, profile.versions(), "test")

    def browse(self, look):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.add_init_script(support.COUNT_ASKS)
                errors: list[str] = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                found = look(page, f"http://127.0.0.1:{httpd.server_address[1]}")
            finally:
                browser.close()
        self.assertEqual(errors, [])
        return found

    def health_check(self):
        """The real health check, which support.py quiets for the other tests."""
        patcher = mock.patch.object(doctor, "workspace_todos", support.WORKSPACE_TODOS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_to_do_starts_with_your_resume_and_picks_it_there(self):
        # #634: four files' names and a heading on another page came first, where one step fills most of setup.
        self.health_check()

        def look(page, base):
            page.goto(f"{base}/")
            page.wait_for_selector("#orders .group-items li")
            first = page.inner_text("#orders .group-items li")
            gold = page.locator("#view-todo .btn.primary:visible").all_inner_texts()
            with page.expect_file_chooser() as chooser:
                page.click("#orders button:has-text('Pick a resume…')")
            page.evaluate("() => refresh()")  # The list is drawn again under an open file picker, once a minute.
            page.wait_for_timeout(300)
            chooser.value.set_files(files=[{"name": "cv.txt", "mimeType": "text/plain", "buffer": CV.encode()}])
            page.wait_for_selector(".profile-import-read")
            page.wait_for_timeout(500)
            return first, gold, page.evaluate("() => [location.hash, document.activeElement.textContent]"), page.is_visible(".profile-import-read")

        first, gold, at, shown = self.browse(look)
        self.assertIn("Start with your resume", first)
        self.assertIn("fills in your contact details, work history and master resume", first)
        self.assertEqual(gold, ["Pick a resume…"])
        self.assertEqual(at, ["#profile", "What Pyrite read from cv.txt"])
        self.assertTrue(shown)

    def test_profile_leads_with_one_gold_button(self):
        self.health_check()

        def look(page, base):
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-import")
            gold = lambda: page.locator("#profile-view .btn.primary:visible").all_inner_texts()
            order = "() => [...document.querySelectorAll('#profile-view section.panel')].map((s) => s.className.replace('panel ', ''))"
            before, sections, words = gold(), page.evaluate(order), page.inner_text("#profile-view")
            asked = lambda: (page.inner_text(".profile-needs"), page.locator(".profile-need:not(.info)").count())
            needs = [asked()]
            self.import_resume(page, base, CV)
            boxes = page.locator(".profile-import .callout").all_inner_texts()
            needs.append(asked())
            page.click(".profile-import button:has-text('Save these')")
            page.wait_for_selector(".profile-imported")
            needs.append(asked())
            after, then = gold(), page.evaluate(order)
            page.goto(f"{base}/#todo")
            page.wait_for_selector("#orders:has-text('Next, draft fact lines')")  # To do has no card, so it keeps it.
            page.goto(f"{base}/#profile")
            page.click(".profile-imported button:has-text('Not now')")
            page.wait_for_selector(".profile-needs:has-text('no achievements yet')")
            return before, sections, words, after, then, needs, boxes

        before, sections, words, after, then, needs, boxes = self.browse(look)
        # Each step is said once: the card says it, so Needs you leaves it out and counts one fewer (#689).
        for said, listed in needs:
            self.assertNotIn("tart with your resume", said)
            self.assertNotIn("Next, draft fact lines", said)
            self.assertEqual(int(re.search(r"(?i)needs you · (\d+)", said).group(1)), listed, said)
        self.assertEqual([box for box in boxes if "Fills in" in box], [])
        self.assertEqual(before, ["Pick a resume…"])
        self.assertEqual(sections[:3], ["profile-import", "profile-setup", "profile-needs"])
        self.assertEqual(words.count("with no AI"), 1)
        self.assertEqual(after, ["Draft fact lines from this resume"])
        self.assertEqual(then[:3], ["profile-imported", "profile-setup", "profile-needs"])

    def test_empty_prospects_and_pipeline_say_what_fills_them(self):
        def look(page, base):
            shown = {}
            for tab, box in (("radar", "#view-radar"), ("pipeline", "#board")):
                page.goto(f"{base}/#{tab}")
                page.wait_for_function("() => state && state.jobs")
                page.wait_for_selector(f"{box} .empty-state")
                shown[tab] = page.inner_text(box)
            page.goto(f"{base}/#radar")
            page.click("#radar button:has-text('Add one')")
            adding = page.is_visible("#add-dialog[open]")
            page.keyboard.press("Escape")
            page.click("#radar button:has-text('Choose companies')")
            page.wait_for_function("() => location.hash === '#profile/companies'")
            page.goto(f"{base}/#pipeline")
            page.click("#board button:has-text('Prospects')")
            page.wait_for_function("() => location.hash === '#radar'")
            # Postings there are, with none left to look at or a filter hiding them, are other things to say.
            said = page.evaluate("""() => {
                const draw = (jobs, find) => { state.jobs = jobs; $("radar-search").value = find; renderRadar(); return $("radar").innerText; };
                const job = { id: 1, status: "passed", company: "Acme", title: "Engineer", promoted: [], rank: 1, score: 1 };
                const watched = state.sources;
                state.sources = [{ source_key: "greenhouse:acme" }];
                const found = [draw([job], ""), draw([{ ...job, status: "new" }], "zebra")];
                state.sources = [{ source_key: "inbox:gmail" }];  // Mail is no board.
                found.push(draw([job], ""));
                state.sources = watched;
                return found;
            }""")
            return shown, adding, said

        shown, adding, (none_left, filtered, no_board) = self.browse(look)
        self.assertIn("The next board check adds any new ones.", none_left)
        self.assertIn("No postings left to look at.", no_board)
        self.assertNotIn("next board check", no_board)
        self.assertIn("No postings yet.", shown["radar"])
        self.assertNotIn("No prospects match", shown["radar"])
        self.assertNotIn("Priority", shown["radar"])  # Nothing to sort or explain yet.
        self.assertTrue(adding)
        self.assertIn("Nothing here yet.", shown["pipeline"])
        self.assertIn("No postings left to look at.", none_left)
        self.assertIn("No prospects match.", filtered)

    def test_where_you_work_waits_for_the_boards_only_until_theyve_been_read(self):
        def look(page, base):
            page.route("**/api/profile/draft", lambda route: route.fulfill(status=400, json={"error": "Not now."}))
            page.goto(f"{base}/#profile/where")
            section, said = "section[aria-label='Your prospects']", []
            page.wait_for_function("() => state && state.jobs")
            page.wait_for_selector(section)
            for run in (None, {"stats": {}}):
                page.evaluate("(run) => { state.last_run = run; renderProfile(); }", run)
                said.append(page.inner_text(section))
            return said
        before, after = self.browse(look)
        self.assertIn("No prospects to count yet. Once Pyrite has read the boards", before)
        self.assertIn("No prospects to count yet.", after)
        self.assertNotIn("Once Pyrite has read", after)

    def test_a_link_followed_as_profile_draws_itself_isnt_undone(self):
        # Profile drawing itself between the address changing and the page following it wrote its own address back.
        def look(page, base):
            page.goto(f"{base}/#profile/companies")
            page.wait_for_function("() => state && state.jobs && profileData && profileAt === 'companies'")
            page.evaluate("() => { location.hash = '#pipeline'; renderProfile(); }")
            page.wait_for_function("() => !$('view-pipeline').hidden", timeout=5000)
            named = page.evaluate("() => location.hash")
            # The address a section answers to is still written as the section is called.
            page.goto(f"{base}/#profile/name")
            page.wait_for_function("() => location.hash === '#profile/basics'", timeout=5000)
            return named

        self.assertEqual(self.browse(look), "#pipeline")

    FILE_ONLY = re.compile(r"\bin (?:a|the) (?:text editor|terminal|file)\b|\btext editor\b")

    def test_everything_that_needs_you_opens_its_section_or_says_its_only_in_a_file(self):
        # #538: a to-do with no button, or one that opens a section named for something else, is a dead end.
        self.health_check()
        example = store.EXAMPLE_ROOT / "profile"

        def left():
            return [n for n in profile.view()["needs"] if "need no code" not in n["title"]]

        def check():
            for need in left():
                with self.subTest(title=need["title"]):
                    target = need["step"] or (need.get("tab") or "").removeprefix("profile/")
                    if target:
                        self.assertIn(target, profile.STEP_IDS)
                    else:
                        self.assertRegex(need["detail"], self.FILE_ONLY)

        check()
        found = server._import_resume({"name": "cv.txt", "data": base64.b64encode(CV.encode()).decode(), "based_on": profile.versions()})
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x"})
        check()
        titles = {need["title"]: need for need in left()}
        self.assertEqual(titles["Your run notes are still empty."]["tab"], "profile/roles")
        letter = next(need for title, need in titles.items() if "cover letter" in title)
        label = next(step["label"] for step in profile.STEPS if step["id"] == letter["step"])
        self.assertIn("letter", label)
        self.assertIn(f"Write it in {label}.", letter["detail"])
        # What only a file holds, all at once.
        for name in ("workday-paste.md", "seed.toml"):
            shutil.copy(example / name, self.root / "profile" / name)
        config = tomledit.set_value(profile.read("config"), "dashboard", "allowed_hosts",
                                    ["workstation", "workstation.example-tailnet.ts.net"])
        (self.root / "profile" / "search.toml").write_text(config, encoding="utf-8", newline="")
        check()
        said = " ".join(need["title"] for need in left())
        for what in ("Workday answers", "before Pyrite", "allowed_hosts"):
            self.assertIn(what, said)
        (self.root / "profile" / "seed.toml").write_text("not toml [", encoding="utf-8")
        (self.root / "profile" / "search.toml").write_text(config.replace("allowed_hosts = [", "allowed_hosts = 'x' # ["), encoding="utf-8",
                                                               newline="")
        check()
        (self.root / "profile" / "seed.toml").write_text('[[application]]\ncompany = "Acme"\ntitle = "x"\nfolder = "applications/gone"\n', encoding="utf-8")
        check()
        self.assertIn("applications/gone", " ".join(need["title"] for need in left()))

    def test_the_run_notes_item_has_a_button(self):
        self.health_check()
        for rel in ("facts.md", "resume.md", "cover-letter.md"):
            path = self.root / "profile" / rel
            path.write_text(path.read_text(encoding="utf-8") + "\n- Something of mine.\n", encoding="utf-8")

        def look(page, base):
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-need")
            page.click(".profile-need:has-text('run notes') button:has-text('Open Roles you want')")
            page.wait_for_function("() => location.hash === '#profile/roles'")

        self.browse(look)

    UNTOUCHED = {"import_facts", "interview", "offlimits", "skills", "blocked", "gaps", "coverage", "my_roles", "generic", "ai_usage"}

    def test_nothing_optional_is_set_until_its_been_used(self):
        # #537: green means done, so an untouched section that says "set" is one people skip.
        status = {step["id"]: step["status"] for step in profile.view()["steps"]}
        self.assertEqual({step for step in self.UNTOUCHED if status[step] == "set"}, set())
        self.facts("## Achievements\n", "## Achievements\n- Cut nightly batch time from 6 hours to 2 hours.\n")
        status = {step["id"]: step["status"] for step in profile.view()["steps"]}
        # Facts typed by hand don't mean either was used: only a save from the section does.
        self.assertEqual({step for step in self.UNTOUCHED if status[step] == "set"}, set())
        for step in ("import_facts", "interview"):
            facts = profile.read("facts").replace("## Achievements", f"## Achievements\n- Kept from {step}.", 1)
            server._save_profile({"changes": {"facts": facts}, "based_on": profile.versions(), "step": step, "reason": "x"})
        status = {step["id"]: step["status"] for step in profile.view()["steps"]}
        self.assertEqual({step for step in self.UNTOUCHED if status[step] == "set"}, {"import_facts", "interview"})

    def test_to_do_is_right_as_soon_as_you_open_it(self):
        # #676: To do kept a step just done, and its count, until the page's next look a minute later.
        self.health_check()
        found = server._import_resume({"name": "cv.txt", "data": base64.b64encode(CV.encode()).decode(), "based_on": profile.versions()})
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x",
                              "imported": {"file": "cv.txt", "text": "x"}})

        def look(page, base):
            seen = []

            def todo(name, there, act):
                page.goto(f"{base}/#todo")
                page.wait_for_function("(t) => $('orders').textContent.includes(t)", arg=there)
                act()
                page.evaluate("() => showTab('todo')")
                try:
                    page.wait_for_function("(t) => !$('orders').textContent.includes(t)", arg=there, timeout=5000)
                    seen.append((name, True))
                except Exception:  # Named below with the ones that went.
                    seen.append((name, False))

            def offer():
                page.goto(f"{base}/#profile")
                page.click(".profile-imported button:has-text('Not now')")

            def where():
                page.goto(f"{base}/#profile/where")
                page.click("button:has-text('No, remote only')")
                page.wait_for_function("() => !location.hash.endsWith('where')")

            def roles():
                page.goto(f"{base}/#profile/roles")
                page.click("button:has-text('+ Add a role type')")
                page.fill("input[aria-label='Role type']", "Robotics")
                page.fill("[aria-label*='titles'] input, input[aria-label*='title']", "robotics engineer")
                page.keyboard.press("Enter")
                page.click(".profile-foot button:has-text('Save and')")
                page.wait_for_function("() => !location.hash.endsWith('roles')")

            def put_back():
                page.goto(f"{base}/#profile")
                page.click(".profile-history .files button")
                page.click(".profile-kept button:has-text('Put back profile/search.toml')")
                page.wait_for_selector("#toast:has-text('Put back')")

            todo("Not now on the resume's offer", "Next, draft fact lines", offer)
            todo("an answer that changes no file", "said where", where)
            todo("a save", "said what roles", roles)
            put_back()
            page.evaluate("() => showTab('todo')")
            page.wait_for_function("() => $('orders').textContent.includes('said what roles')", timeout=5000)
            badge = page.inner_text("#count-todo")
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-needs h2")
            return seen, badge, page.inner_text(".profile-needs h2").split("·")[1].strip()

        seen, badge, needs = self.browse(look)
        self.assertEqual([name for name, gone in seen if not gone], [])
        self.assertEqual(badge, needs)

    def test_empty_run_notes_are_a_note_and_not_a_step(self):
        # They're optional, so a finished setup doesn't say something still needs you (#537).
        self.health_check()
        for rel in ("facts.md", "resume.md", "cover-letter.md"):
            path = self.root / "profile" / rel
            path.write_text(path.read_text(encoding="utf-8") + "\n- Something of mine.\n", encoding="utf-8")
        need = next(n for n in profile.view()["needs"] if "run notes" in n["title"])
        self.assertEqual((need["severity"], need["tab"]), ("info", "profile/roles"))
        self.assertFalse([o for o in pagestate._setup_orders(store.load_config()) if "run notes" in o["text"]])

    def imported(self):
        found = server._import_resume({"name": "cv.txt", "data": base64.b64encode(CV.encode()).decode(), "based_on": profile.versions()})
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x"})

    def test_an_empty_letter_says_so_where_it_said_it_passes(self):
        # #682: green over the one thing missing, and nothing on the page said what setup was waiting for.
        self.health_check()
        self.imported()

        def look(page, base):
            page.goto(f"{base}/#profile/masters")
            page.wait_for_selector(".profile-unwritten")
            page.wait_for_timeout(300)
            read = lambda: (page.inner_text(".profile-aside"), page.inner_text(".profile-dirty"))
            before = read()
            at = page.evaluate("() => [document.activeElement.getAttribute('aria-label'), document.activeElement.getBoundingClientRect().top < innerHeight]")
            described = page.evaluate("() => $(document.activeElement.getAttribute('aria-describedby')).textContent")
            page.fill("[aria-label=Letter]", "I write state estimators for field robots.")
            page.wait_for_function("() => !document.querySelector('.profile-unwritten')")
            typed = read()
            page.fill("[aria-label=Letter]", " ")
            page.wait_for_selector(".profile-unwritten")
            page.click(".profile-unwritten a")
            page.wait_for_function("() => location.hash === '#settings/run'")
            return before, at, described, typed

        (aside, foot), at, described, (written, _) = self.browse(look)
        self.assertIn("Not written yet. Every letter starts from this one.", aside)
        self.assertNotIn("Passes", aside.split("cover-letter.md")[1])
        self.assertEqual(foot, "Still to write: the cover letter.")
        self.assertEqual(at, ["Letter", True])
        self.assertIn("Not written yet.", described)
        self.assertIn("Passes the fact check.", written.split("cover-letter.md")[1])

    def test_with_letters_off_an_empty_one_isnt_missing(self):
        self.imported()
        config = tomledit.set_value(profile.read("config"), "run", "cover_letters", False)
        profile.write({"config": config}, profile.versions(), "test")
        self.assertFalse(steps.view()["letter_unwritten"])
        self.assertFalse(steps.draft("masters", {}, profile.versions())["preview"]["letter"]["unwritten"])
        self.assertEqual(self.step("masters")["status"], "set")

    def test_when_setup_ends_focus_is_on_the_line_that_says_so(self):
        # A keyboard or a screen reader was left on the word Profile, with nothing said (r3/findings-ux.md).
        finished = {step["id"]: (step["id"] != "companies", "") for step in profile.STEPS}
        for patcher in (mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=finished)):
            patcher.start()
            self.addCleanup(patcher.stop)

        def look(page, base):
            page.goto(f"{base}/#profile/companies")
            page.fill("input[aria-label='A careers page address']", "boards.greenhouse.io/northfield")
            page.wait_for_selector("text=Add to the watchlist")
            page.fill("input[aria-label=\"The company's name\"]", "Northfield Robotics")
            page.press("input[aria-label=\"The company's name\"]", "Enter")
            heading = page.inner_text("h3:has-text('Watched boards')")
            back = page.evaluate("() => document.activeElement.getAttribute('aria-label')")
            finished["companies"] = (True, "")
            page.click(".profile-foot button:has-text('Save and finish')")
            page.wait_for_selector(".profile-setup.done")
            page.wait_for_timeout(400)
            return heading, back, page.evaluate("() => document.activeElement.textContent")

        heading, back, at = self.browse(look)
        self.assertEqual(heading, "Watched boards (1)")  # Enter adds, as it does in the other boxes.
        self.assertEqual(back, "A careers page address")
        self.assertEqual(at, "Every required section is set")

    def test_a_board_checked_by_hand_is_named_not_counted(self):
        def said(boards, watch=None):
            cfg = {"manual_check": [{"name": name, "url": "https://example.com"} for name in boards], "watch": watch or {}}
            return profile._companies_said(cfg)
        self.assertEqual(said(["LinkedIn"]), "None watched yet, LinkedIn (check by hand)")
        self.assertEqual(said([]), "None watched yet")
        self.assertEqual(said(["LinkedIn", "Indeed", "Acme"], {"greenhouse": {"a": "A", "b": "B"}}), "2 watched, 3 to check by hand")

    LINKEDIN = '[[manual_check]]\nname = "LinkedIn"\nurl = "https://www.linkedin.com/jobs/"\n'

    def test_a_site_you_check_by_hand_finishes_companies_to_watch(self):
        # The LinkedIn that a workspace comes with is no company of yours, so by itself it finishes nothing.
        def finished(more):
            path = self.root / "profile" / "search.toml"
            text = path.read_text(encoding="utf-8")
            self.addCleanup(path.write_bytes, path.read_bytes())
            start = text.index("[[manual_check]]")
            end = text.index("\n\n", start)
            path.write_text(text[:start] + more + text[end:], encoding="utf-8", newline="")
            cfg = store.load_config()
            todo = [t for t in support.WORKSPACE_TODOS(self.root, cfg) if t.get("step") == "companies"]
            self.assertEqual(self.step("companies")["status"] == "set", not todo)
            path.write_text(text, encoding="utf-8", newline="")
            return not todo
        yours = '[[manual_check]]\nname = "Contoso"\nurl = "https://contoso.example/careers"\n'
        self.assertTrue(finished(self.LINKEDIN + "\n" + yours))
        self.assertTrue(finished(yours))
        self.assertTrue(finished('[[manual_check]]\nname = "Contoso"\n'))  # A name is all it needs.
        self.assertFalse(finished(self.LINKEDIN))
        self.assertFalse(finished(self.LINKEDIN + 'why = "Mine now"\n'))
        self.assertFalse(finished(""))

    def test_to_do_doesnt_send_you_to_boards_you_dont_watch(self):
        def look(page, base):
            page.goto(f"{base}/#todo")
            page.wait_for_selector("#orders .first-steps")
            said = page.inner_text("#orders .first-steps span")
            buttons = page.locator("#orders .first-steps button").all_inner_texts()
            page.click("#orders .first-steps button:has-text('Add a posting')")
            page.wait_for_selector("#add-dialog[open]")
            page.keyboard.press("Escape")
            # One you added isn't the boards' doing either.
            page.evaluate("() => { state.jobs = [{ ...{ status: 'new' }, id: 1 }]; }")
            kept = page.evaluate("() => firstSteps().querySelector('span').textContent")
            return said, buttons, kept

        said, buttons, kept = self.browse(look)
        self.assertTrue(said.endswith("You watch no company's board, so add the postings you find."), said)
        self.assertEqual(buttons, ["Add a posting"])
        self.assertTrue(kept.startswith("Prospects has 1 posting."), kept)

    def test_to_do_promises_a_morning_run_only_where_one_is_set_up(self):
        def look(page, base):
            page.goto(f"{base}/#todo")
            page.wait_for_selector("#orders .first-steps")
            return page.evaluate("""() => {
              state.sources = [{ source_key: 'greenhouse:contoso', company: 'Contoso' }];
              const said = (checks, paused = null) => {
                state.health = { checks };
                state.paused = paused;
                state.jobs = [];
                const pan = firstSteps().textContent;
                state.jobs = [{ id: 1, status: 'new' }];
                state.last_run = { stats: { postings: 1 } };
                const kept = firstSteps().textContent;
                state.last_run = null;
                return [pan.includes(', as the morning run will each day'), kept.includes(', or the morning run will')];
              };
              const at = (id, timer) => ({ id, state: 'ok', timer });
              return {
                both: said([at('pan', '07:00'), at('run', '08:00')]), none: said([at('pan', ''), at('run', '')]),
                unknown: said([{ id: 'pan', state: 'ok' }, { id: 'run', state: 'ok' }]), broken: said([]),
                pan: said([at('pan', '07:00'), at('run', '')]), run: said([at('pan', ''), at('run', '08:00')]),
                paused: said([at('pan', '07:00'), at('run', '08:00')], { since: '2026-12-01T00:00:00Z' }),
              };
            }""")

        self.assertEqual(self.browse(look), {
            "both": [True, True], "none": [False, False], "unknown": [False, False], "broken": [False, False],
            "pan": [True, False], "run": [False, True], "paused": [False, False]})

    def test_the_demos_card_counts_the_boards_its_section_lists(self):
        # The section shows the demo's own watchlist, and the card read search.toml, which watches none.
        with mock.patch.object(profile.store, "IS_EXAMPLE", True):
            said = next(s for s in profile.view()["steps"] if s["id"] == "companies")["summary"]
            listed = len(companies._companies_view(profile._config(profile.read("config"))[0])["boards"])
        self.assertGreater(listed, 1)
        self.assertTrue(said.startswith(f"{listed} watched"), said)

    def test_to_do_and_profile_count_the_same(self):
        # #537: To do said 3 and Profile 4, and with an imported resume's offer standing To do had one of its own.
        self.health_check()

        def both():
            needs = [n for n in profile.view()["needs"] if n["severity"] != "info"]
            orders = pagestate._setup_orders(store.load_config())
            self.assertEqual([o["text"] for o in orders], [n["title"] for n in needs])
            return [o["text"] for o in orders]

        self.assertEqual(both()[0], "Start with your resume")
        missing = [{"severity": "bad", "what": "Nothing here builds documents.", "fix": "Install one.", "step": "tools"}]
        with mock.patch.object(doctor, "program_todos", return_value=missing):
            self.assertEqual(both()[0], "Nothing here builds documents.")
        found = server._import_resume({"name": "cv.txt", "data": base64.b64encode(CV.encode()).decode(), "based_on": profile.versions()})
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x",
                              "imported": {"file": "cv.txt", "text": "x"}})
        texts = both()
        self.assertEqual(texts[0], "cv.txt is saved. Next, draft fact lines from it")
        self.assertFalse([text for text in texts if "no achievements yet" in text], texts)  # The same step, said once.
        server._resume_offer({"answer": "not_now"})
        self.assertTrue([text for text in both() if "no achievements yet" in text])

    def test_until_setup_is_done_the_required_sections_come_first_and_the_rest_fold(self):
        self.health_check()
        config = tomledit.set_value(profile.read("config"), "work_search", "claiming", False)  # As `pyrite init` leaves it.
        profile.write({"config": config}, profile.versions(), "test")

        def look(page, base):
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-optional")
            shown = page.locator(".profile-card:visible b").all_inner_texts()
            needs = page.inner_text(".profile-needs h2")
            page.wait_for_selector("#count-todo:not(:empty)")  # Counted from the state, which can come after the profile.
            badge = page.inner_text("#count-todo")
            page.click(".profile-optional > summary")
            folded = page.locator(".profile-optional .profile-card").all_inner_texts()
            page.click(".profile-optional button:has-text('Turn on Work search')")
            page.wait_for_function("() => location.hash === '#settings/work_search'")
            page.evaluate("() => { profileData.guide.active = false; showTab('profile'); }")
            workspace.finish_setup()
            page.reload()
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-card")
            return shown, needs, badge, folded, page.locator(".profile-optional").count(), page.locator(".profile-card:visible").count()

        shown, needs, badge, folded, later, cards = self.browse(look)
        required = [step["label"] for step in profile.STEPS if step["required"]]
        self.assertEqual(shown, required)
        # Needs you leaves the resume to the card above it, so it's one fewer than To do's (#689).
        self.assertEqual((needs.split("·")[1].strip(), badge), ("3", "4"))
        self.assertEqual(len(folded), len(profile.STEPS) - len(required))
        self.assertFalse([card for card in folded if "\nset" in card and not card.startswith(("Tools check", "Schedule"))], folded)
        self.assertTrue([card for card in folded if card.startswith("Import facts") and "optional" in card.lower()])
        self.assertEqual((later, cards), (0, len(profile.STEPS)))

    def test_setup_moves_on_to_the_next_section_a_draft_needs(self):
        self.health_check()

        def look(page, base):
            seen = []
            page.goto(f"{base}/#profile/basics")
            for _ in range(8):
                page.wait_for_selector(".profile-foot .btn.primary")
                support.settled(page)
                at = page.evaluate("location.hash.split('/')[1] || ''")
                if not at or at in seen:
                    break
                seen.append(at)
                # The address moves on before the next section is drawn, and until then this one's button is still there.
                page.eval_on_selector(".profile-foot", "(foot) => { foot.dataset.left = 'yes'; }")
                page.click(".profile-foot button:has-text('Continue')")
                page.wait_for_function("(was) => !location.hash.endsWith(was) && !document.querySelector('.profile-foot[data-left]')", arg=at)
            page.goto(f"{base}/#profile/skills")
            page.click(".profile-foot button:has-text('Skip for now')")
            page.wait_for_function("() => !location.hash.endsWith('skills')")
            return seen, page.evaluate("location.hash")

        seen, after_optional = self.browse(look)
        self.assertEqual(seen, ["basics", "history", "achievements", "masters", "roles", "where", "companies"])
        self.assertEqual(after_optional, "#profile/masters")

    # ---- Where you'll work is asked once (#680) ----

    TOWN = "Springfield, IL"

    def step(self, step_id):
        return next(step for step in profile.view()["steps"] if step["id"] == step_id)

    def lives_in(self, place):
        self.facts("## Contact\n", f"## Contact\n{place} · (555) 010-0199 · jordan.lee@example.com\n")

    def put(self, name, text):
        (self.root / "profile" / name).write_bytes(text.encode())  # With the line endings it was read with.

    def kept(self, location):
        return score.classify_location(location, "", store.load_config())

    def test_setup_waits_until_it_knows_where_youll_work(self):
        # #680: remote alone counted as an answer, so setup said done while every onsite job in the user's town was dropped.
        self.health_check()
        self.lives_in(self.TOWN)
        self.assertEqual(self.kept(self.TOWN), "out")
        found = self.step("where")
        self.assertEqual((found["status"], found["summary"]), ("attention", "Remote only so far"))
        self.assertIn("where", profile.view()["guide"]["left"])
        said = [n for n in profile.view()["needs"] if n["step"] == "where"]
        self.assertEqual(len(said), 1)
        self.assertIn(said[0]["title"], [order["text"] for order in pagestate._setup_orders(store.load_config())])
        # Changing something else there isn't an answer.
        config = tomledit.set_value(profile.read("config"), "market", "state", "Illinois")
        server._save_profile({"changes": {"config": config}, "based_on": profile.versions(), "step": "where"})
        self.assertEqual(self.step("where")["status"], "attention")

    def test_each_way_of_saying_where_is_an_answer(self):
        self.health_check()
        self.lives_in(self.TOWN)
        blank = profile.read("config")
        ways = (("places", [("places", [self.TOWN])], "local"), ("miles", [("home", self.TOWN), ("radius_miles", 25)], "local"),
                ("a pattern", [("local", ["springfield"])], "local"), ("relocating", [("accept_relocation", True)], "unknown"),
                ("home with no miles", [("home", self.TOWN)], None), ("no remote either", [("accept_remote", False)], None))
        for name, values, kind in ways:
            with self.subTest(name):
                config = blank
                for key, value in values:
                    config = tomledit.set_value(config, "location", key, value)
                self.put("search.toml", config)
                self.assertEqual(self.step("where")["status"], "set" if kind else "attention")
                self.assertEqual(self.kept(self.TOWN), kind or "out")

    def test_remote_only_is_an_answer_and_changes_no_file(self):
        self.health_check()
        self.lives_in(self.TOWN)
        before = profile.versions()
        data = server._save_profile({"changes": {}, "based_on": before, "step": "where", "remote_only": True})
        self.assertEqual(profile.versions(), before)
        found = next(step for step in data["steps"] if step["id"] == "where")
        self.assertEqual((found["status"], found["summary"]), ("set", "Remote"))
        self.assertTrue(workspace.setting_up())
        # Turning remote roles off afterwards leaves nothing kept at all, so it's asked again.
        config = tomledit.set_value(profile.read("config"), "location", "accept_remote", False)
        server._save_profile({"changes": {"config": config}, "based_on": profile.versions(), "step": "where"})
        self.assertEqual(self.step("where")["status"], "attention")

    def test_a_workspace_already_set_up_isnt_asked_where(self):
        self.health_check()
        self.lives_in(self.TOWN)
        workspace.finish_setup()
        self.assertEqual(self.step("where")["status"], "set")
        self.assertFalse([n for n in profile.view()["needs"] if n["step"] == "where"])
        with self.assertRaises(ValueError):  # Nothing to answer, and nothing to save.
            server._save_profile({"changes": {}, "based_on": profile.versions(), "step": "where", "remote_only": True})

    def test_a_census_list_that_wont_download_doesnt_hold_setup_up(self):
        # Pyrite tries again by itself and keeps the home town by name, so there's nothing for the user to do about it.
        self.health_check()
        self.lives_in(self.TOWN)
        config = profile.read("config")
        for key, value in (("home", self.TOWN), ("radius_miles", 25)):
            config = tomledit.set_value(config, "location", key, value)
        self.put("search.toml", config)
        need = next(n for n in profile.view()["needs"] if "Miles from home" in n["title"])
        self.assertEqual((need["step"], need["tab"]), (None, "profile/where"))
        self.assertEqual(self.step("where")["status"], "set")

    def answer_where(self, place, press, typed=None):
        """Open Where you'll work in a workspace whose contact line gives `place`, press an answer, and say what followed."""
        blank = profile.read("facts")
        if place:
            self.lives_in(place)

        def look(page, base):
            page.goto(f"{base}/#profile/where")
            page.wait_for_selector(".profile-where-ask")
            asked = page.inner_text(".profile-where-ask")
            if typed is not None:
                page.fill(".profile-where-ask input", typed)
            page.click(f".profile-where-ask button:has-text('{press}')")
            page.wait_for_function("() => location.hash !== '#profile/where' || document.querySelector('.profile-where-ask [role=alert]').textContent")
            page.wait_for_load_state("networkidle")
            return asked, page.evaluate("location.hash"), page.evaluate("(document.querySelector('.profile-where-ask [role=alert]') || {}).textContent")

        try:
            return self.browse(look)
        finally:
            self.put("facts.md", blank)

    def test_one_press_answers_where_and_setup_goes_on(self):
        self.health_check()
        config = profile.read("config")
        for press, onsite, near in (("Yes, and towns nearby", "local", 25), ("Only Springfield", "local", None), ("No, remote only", "out", None)):
            with self.subTest(press):
                self.put("search.toml", config)
                workspace._start_setup(self.root)
                asked, at, _said = self.answer_where(self.TOWN, press)
                self.assertIn("Do you want onsite jobs in Springfield, IL?", asked)
                self.assertEqual(at, "#profile/companies")
                self.assertEqual(self.kept(self.TOWN), onsite)
                self.assertEqual(self.kept("Remote - US"), "remote")
                self.assertEqual(store.load_config()["location"].get("radius_miles"), near)
                self.assertEqual(self.step("where")["status"], "set")

    def test_with_no_town_in_your_contact_line_it_asks_for_one(self):
        self.health_check()
        config = profile.read("config")
        for typed, press, at, kept in (
                ("Springfield, IL", "There, and towns nearby", "#profile/companies", "local"),
                ("Springfield, IL", "Only there", "#profile/companies", "local"),
                ("", "Only there", "#profile/where", "out"),
                ("62701", "Only there", "#profile/where", "out"),
                ("Toronto, Ontario", "There, and towns nearby", "#profile/where", "out"),
                ("", "No, remote only", "#profile/companies", "out")):
            with self.subTest(typed=typed, press=press):
                self.put("search.toml", config)
                workspace._start_setup(self.root)
                asked, went, said = self.answer_where("", press, typed)
                self.assertIn("Where do you want onsite jobs?", asked)
                self.assertEqual(went, at)
                self.assertEqual(bool(said), at == "#profile/where", said)
                self.assertEqual(self.kept(typed or self.TOWN), kept)
                self.assertEqual(self.step("where")["status"], "set" if at != "#profile/where" else "attention")

    def test_a_contact_line_that_says_remote_isnt_a_town(self):
        asked, _at, _said = self.answer_where("Remote, US", "No, remote only")
        self.assertIn("Where do you want onsite jobs?", asked)

    def test_with_no_workspace_yet_nothing_asks_github(self):
        # #587: the form asks whether Pyrite may ask GitHub, so nothing does until it's answered. Making the workspace
        # restarts the dashboard, whose settings then hold the answer.
        asked = []

        def look(page, base):
            page.goto(f"{base}/")
            page.wait_for_selector("#setup-dialog[open]")
            page.wait_for_load_state("networkidle")
            page.evaluate("() => checkUpdate()")
            return page.is_visible("#update-open"), page.evaluate("() => helpUpdates().textContent")

        with mock.patch.object(server, "update_state", UPDATE_STATE), mock.patch.object(server, "IS_EXAMPLE", True), \
                mock.patch.object(pagestate, "IS_EXAMPLE", True), \
                mock.patch.object(store, "IS_EXAMPLE", True), mock.patch.object(store, "NEEDS_SETUP", True), \
                mock.patch.object(store, "nothing_named", return_value=True), \
                mock.patch.object(update, "moved", return_value=None), \
                mock.patch.object(update, "check", side_effect=lambda *a, **k: asked.append(k) or {"available": True, "behind": 3, "why_not": "x"}):
            offered, said = self.browse(look)
        self.assertEqual((asked, offered), ([], False))
        self.assertEqual(said, "The demo doesn't ask GitHub for a newer Pyrite.")

    def test_a_folder_that_is_a_workspace_already_is_offered_as_it_is(self):
        # #306: the form said to run `pyrite init … --use`, and had no way to use the folder.
        sent = []

        def answer(route):
            sent.append(route.request.post_data_json)
            used = sent[-1].get("use")
            route.fulfill(status=200 if used else 400, json={"folder": "/work/mine", "used": True, "restarting": False, "server": "x"} if used
                          else {"error": "/work/mine already holds a workspace, so nothing was made.", "workspace": "/work/mine"})

        def look(page, base):
            page.route("**/api/setup", answer)
            page.goto(f"{base}/")
            page.wait_for_selector("#setup-dialog[open]")
            before = page.is_visible("#setup-use")
            page.fill("#setup-name", "Sam Doe")
            page.fill("#setup-folder", "../mine")
            page.click("#setup-go")
            page.wait_for_selector("#setup-use:visible")
            focused = page.evaluate("() => document.activeElement.id")
            page.fill("#setup-folder", "../other")
            other = page.is_visible("#setup-use")
            page.click("#setup-go")
            page.wait_for_selector("#setup-use:visible")
            page.click("#setup-use")
            page.wait_for_function("() => $('setup-note').textContent.startsWith('Using')")
            return before, focused, other, page.inner_text("#setup-error")

        with mock.patch.object(server, "update_state", UPDATE_STATE), mock.patch.object(server, "IS_EXAMPLE", True), \
                mock.patch.object(pagestate, "IS_EXAMPLE", True), \
                mock.patch.object(store, "IS_EXAMPLE", True), mock.patch.object(store, "NEEDS_SETUP", True), \
                mock.patch.object(store, "nothing_named", return_value=True):
            self.assertEqual(self.browse(look), (False, "setup-use", False, ""))
        self.assertEqual(sent[-1], {"folder": "/work/mine", "use": True})

    def import_resume(self, page, base, text, name="cv.txt"):
        """Pick a resume on Profile, as with Pick a resume…, and wait for what it read."""
        page.goto(f"{base}/#profile")
        page.wait_for_selector(".profile-import button")
        page.evaluate("() => { window.saidAll = []; new MutationObserver(() => { const t = $('said').textContent; "
                      "if (t) saidAll.push(t); }).observe($('said'), { childList: true, characterData: true, subtree: true }); }")
        page.set_input_files(".profile-import input[type=file]", files=[{"name": name, "mimeType": "text/plain", "buffer": text.encode()}])
        page.wait_for_selector(".profile-import-read")

    def test_an_import_asks_which_name_and_the_pick_is_what_is_saved(self):
        # #610: a resume headed with a middle initial was saved without a word, and then no draft could pass.
        def look(page, base):
            self.import_resume(page, base, CV)
            asked = page.inner_text(".profile-import fieldset")
            picked = page.locator(".profile-import fieldset input:checked").evaluate("(el) => el.parentElement.textContent")
            before = page.inner_text(".profile-import")
            page.get_by_role("radio", name="Jordan Lee").check()
            files = page.inner_text(".profile-import .profile-changes summary")
            heading = page.inner_text(".profile-import-read h3")
            focused = page.evaluate("() => document.activeElement.type")
            page.click(".profile-import button:has-text('Save these')")
            page.wait_for_selector(".profile-imported")
            return asked, picked, before, files, heading, focused

        asked, picked, before, files, heading, focused = self.browse(look)
        self.assertIn("Which name goes on your documents?", asked)
        self.assertIn("Jordan A. Lee", picked)
        self.assertIn("search.toml", before)
        self.assertNotIn("search.toml", files)  # Keeping yours changes only the resume's line.
        self.assertEqual((heading, focused), ("Jordan Lee", "radio"))
        self.assertEqual(profile.read("resume").splitlines()[0], "# Jordan Lee")
        self.assertFalse([t for t in support.WORKSPACE_TODOS(self.root, store.load_config()) if t.get("severity") == "bad"])

    def test_a_long_file_name_wraps_on_a_phone(self):
        # The name is one word to the browser, in the preview, the saved card and To do.
        def look(page, base):
            page.set_viewport_size({"width": 390, "height": 844})
            wide = "() => document.documentElement.scrollWidth"
            self.import_resume(page, base, CV, name="resume_" * 20 + ".txt")
            preview = page.evaluate(wide)
            page.click(".profile-import button:has-text('Save these')")
            page.wait_for_selector(".profile-imported")
            saved = page.evaluate(wide)
            page.goto(f"{base}/#todo")
            page.wait_for_selector("#orders:has-text('resume_')")
            return preview, saved, page.evaluate(wide)

        self.assertEqual(self.browse(look), (390, 390, 390))

    def test_an_import_says_one_line_puts_you_on_the_preview_and_leaves_no_stray_separator(self):
        # #590, #594.
        def look(page, base):
            self.import_resume(page, base, CV)
            page.wait_for_timeout(400)
            said = page.evaluate("() => saidAll")
            live = page.evaluate("() => Boolean(document.querySelector('.profile-import-read').closest('[aria-live], [role=status], [role=alert]'))")
            focused = page.evaluate("() => [document.activeElement.tagName, document.activeElement.textContent]")
            read = page.inner_text(".profile-import-read")
            page.click(".profile-import button:has-text('Not now')")
            back = page.evaluate("() => document.activeElement.textContent")
            self.import_resume(page, base, CV)
            page.click(".profile-import button:has-text('Save these')")
            page.wait_for_selector(".profile-imported")
            page.goto(f"{base}/#profile/masters")
            page.wait_for_selector(".profile-block")
            return said, live, focused, read, back, page.inner_text(".profile-form")

        said, live, focused, read, back, form = self.browse(look)
        self.assertEqual(said, ["Read cv.txt: 2 jobs, 3 bullets. Review it below."])
        self.assertFalse(live)
        self.assertEqual(focused, ["H3", "What Pyrite read from cv.txt"])
        self.assertEqual(back, "Pick a resume…")
        for shown in (read, form):
            self.assertIn("Postdoctoral Researcher, Robot Perception Lab | 2023 – Present", shown)
            self.assertNotRegex(shown, r"\|\s*\|")

    def test_the_achievement_builder_promises_no_more_of_a_draft_than_its_asked(self):
        self.facts("## Contact\n", "## Machines\n\n- Wired panels.\n\n## Contact\n")

        def look(page, base):
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector(".profile-builder", state="attached")
            page.evaluate("() => { document.querySelector('.profile-builder').open = true; }")
            page.fill(".profile-builder input >> nth=0", "Cut setup time")
            page.fill(".profile-builder input >> nth=3", "on second shift")
            page.wait_for_selector(".profile-builder .callout")
            return page.inner_text(".profile-builder .callout"), page.inner_text(".profile-builder")

        said, builder = self.browse(look)
        self.assertIn("Saved with it as a wording rule: drafts are asked to keep “on second shift”.", said)
        self.assertIn("Drafts are asked to keep it.", builder)

    def watch_a_board(self):
        """To do's words about the boards are for a search that watches one."""
        path = self.root / "profile" / "search.toml"
        path.write_text(tomledit.set_value(path.read_text(encoding="utf-8"), "watch.greenhouse", "contoso", "Contoso"), encoding="utf-8", newline="")

    def test_an_empty_to_do_says_what_happens_next(self):
        self.watch_a_board()

        def look(page, base):
            page.goto(f"{base}/")
            page.wait_for_selector("#orders li")
            return page.inner_text("#orders")

        # A new workspace has setup items, so To do isn't empty; with none, it says what comes next.
        with mock.patch.object(pagestate, "_setup_orders", return_value=[]):
            shown = self.browse(look)
        self.assertIn("The boards haven't been checked", shown)
        self.assertIn("Check the boards now reads every company you watch", shown)
        self.assertIn("Your first week", shown)

    def test_no_text_is_joined_with_a_stray_quote(self):
        # A template literal that ends in a quote, joined to the next string, shows the quote mid-sentence, as
        # 'Check the boards "now reads' did (#305). The browser tests above can't run everywhere, so this reads the source.
        stray = [f"{script.name}: {line.strip()}" for script in sorted(server.STATIC.rglob("*.js"))
                 for line, after in itertools.pairwise(script.read_text(encoding="utf-8").splitlines())
                 if line.endswith('"`') and after.lstrip().startswith("+ ")]
        self.assertEqual(stray, [])

    def test_setup_leftovers_open_their_section_and_still_say_what_happens_next(self):
        # Every required section set, with the optional run notes left empty (#305).
        leftover = {"rank": 0, "kind": "Finish setup", "job_id": None, "text": "Your run notes are still empty.",
                    "detail": "Claude writes from them.", "tab": "profile/roles"}
        self.watch_a_board()

        def look(page, base):
            page.goto(f"{base}/")
            page.wait_for_selector("#orders li")
            # Each drawn and read at once, since the page's own refresh would draw the server's list over it.
            return page.evaluate("""(order) => {
                const draw = (guide) => { state.guide = guide; state.inbox = null; state.orders = [order]; renderOrders(); return $("orders").innerText; };
                return [draw(null), draw({ active: true })];
            }""", leftover)

        with mock.patch.object(pagestate, "_setup_orders", return_value=[]):
            shown, during = self.browse(look)
        self.assertIn("Your run notes are still empty.", shown)
        self.assertIn("Check the boards now", shown)
        self.assertIn("Your first week", shown)
        self.assertNotIn("Nothing needs you", shown)
        # While the required sections are still being set up, the setup items are what comes next.
        self.assertNotIn("Your first week", during)

    def test_where_youll_work_offers_your_town(self):
        # Once setup is over, when it's an offer and not a question setup waits on (#680).
        workspace.finish_setup()
        self.facts("## Contact\n", "## Contact\nSpringfield, IL · (555) 010-0199 · jordan.lee@example.com\n")

        def look(page, base):
            page.goto(f"{base}/#profile/where")
            page.wait_for_selector(".profile-town")
            offered = page.inner_text(".profile-town")
            page.click(".profile-town button:has-text('Add Springfield, IL as a place')")
            page.wait_for_function("() => !document.querySelector('.profile-town')")
            return offered, page.inner_text(".profile-main")

        offered, after = self.browse(look)
        self.assertIn("Onsite jobs in Springfield, IL", offered)
        self.assertIn("Springfield, IL", after)

    def test_roles_you_want_takes_skills_in_plain_words(self):
        def look(page, base):
            page.goto(f"{base}/#profile/roles")
            page.wait_for_selector("[aria-label=\"Skills you'd like to use\"]")
            section = "[aria-label=\"Skills you'd like to use\"]"
            page.fill(f"{section} input", "Kubernetes")
            page.press(f"{section} input", "Enter")
            page.wait_for_selector(".profile-review details")
            return page.inner_text(section), page.inner_text(".profile-review")

        section, review = self.browse(look)
        self.assertIn("Kubernetes", section)
        self.assertIn("search.toml", review)

    def test_a_first_role_type_is_a_name_a_title_and_a_short_way_to_save(self):
        # #690: 46 Tab stops past working defaults and regular expressions, a red line before the title could be typed,
        # and a 60-word note about rescoring prospects nobody has yet.
        def look(page, base):
            page.goto(f"{base}/#profile/roles")
            page.click("button:has-text('+ Add a role type')")
            red = lambda: page.locator(".profile-review .callout.bad").all_inner_texts()
            page.locator("[aria-label='Role type']").press_sequentially("Robotics", delay=15)
            page.wait_for_timeout(700)
            typing = red()
            page.keyboard.press("Tab")
            page.wait_for_timeout(500)
            within = red()  # Still in that role type, on its way to the titles.
            page.focus("[aria-label='A job title to try']")
            page.wait_for_selector(".profile-review .callout.bad")
            left = red()
            title = "[aria-label='A job title, such as data engineer']"
            page.fill(title, "robotics engineer")
            page.press(title, "Enter")
            page.wait_for_selector(".profile-review details")
            notes = page.locator(".profile-review .callout").all_inner_texts()
            stops = 0
            while not page.evaluate("() => document.activeElement.textContent.startsWith('Save and')") and stops < 80:
                page.keyboard.press("Tab")
                stops += 1
            shown = page.inner_text(".profile-main")
            fold = page.locator(".profile-main details", has_text="score limits").last
            return typing, within, left, notes, stops, shown, fold.text_content()

        typing, within, left, notes, stops, shown, fold = self.browse(look)
        self.assertEqual((typing, within), ([], []))
        self.assertIn("needs at least one job title", left[0])
        self.assertEqual(notes, [])
        self.assertLessEqual(stops, 26)
        self.assertRegex(shown, r"(?m)^Advanced$")
        self.assertIn("Not internships", shown)
        for hidden in ("co-?op", "Top-level words", "The least a board check keeps", "Roles so far", "What drafts lead with"):
            self.assertNotIn(hidden, shown)
            self.assertIn(hidden, fold)

    def test_a_role_type_left_half_filled_isnt_lost_without_a_word(self):
        def look(page, base):
            page.goto(f"{base}/#profile/roles")
            page.click("button:has-text('+ Add a role type')")
            page.locator("[aria-label='Role type']").press_sequentially("Robotics", delay=15)
            page.wait_for_timeout(500)
            page.click(".profile-foot .btn.primary")
            page.wait_for_selector(".profile-review .callout.bad")
            page.wait_for_timeout(300)
            return page.evaluate("location.hash"), page.input_value("[aria-label='Role type']")

        self.assertEqual(self.browse(look), ("#profile/roles", "Robotics"))

    def drafted(self, section, press, answer, between=None):
        """Run Draft facts in `section` with the server answering `answer`, and say where focus was while it ran and after,
        what was announced, and what the page shows."""
        going = threading.Event()

        def suggest(body):
            going.wait(20)
            if isinstance(answer, Exception):
                raise answer
            return answer

        def look(page, base):
            page.goto(f"{base}/#profile/{section}")
            page.wait_for_selector(".profile-main textarea")
            page.wait_for_load_state("networkidle")
            page.fill(".profile-main textarea", "Built a state estimator for field robots.")
            page.evaluate("""() => { window.heard = []; new MutationObserver((all) => all.forEach((m) => {
                const live = (m.target.nodeType === 1 ? m.target : m.target.parentElement);
                if (live && live.isConnected && live.closest("[aria-live], [role=status], [role=alert]") && live.textContent.trim()) heard.push(live.textContent); }))
                .observe(document.body, { childList: true, characterData: true, subtree: true }); }""")
            page.focus(f"button:has-text('{press}')")
            page.keyboard.press("Enter")
            page.wait_for_timeout(200)
            during = page.evaluate("() => document.activeElement.textContent")
            if between:
                between(page)
            going.set()
            page.wait_for_selector("text=/lines? to look at|couldn't be read|No lines/")
            page.wait_for_timeout(700)
            return (during, page.evaluate("() => document.activeElement.textContent"),
                    page.evaluate("() => document.activeElement.getBoundingClientRect().top > 50 && [...document.querySelectorAll('.profile-suggested ~ section')]"
                                  ".every((s) => s.getBoundingClientRect().bottom < innerHeight - 60)"),
                    page.evaluate("() => heard"), page.inner_text(".profile-main") if page.is_visible(".profile-main") else page.inner_text("#toast"))

        with mock.patch.dict(server.PROFILE_WRITES, {"/api/profile/suggest-facts": suggest}):
            return self.browse(look)

    LINES = {"dropped": 0, "suggestions": [
        {"text": "Built a state estimator for field robots", "quote": "Built a state estimator for field robots.", "section": "Achievements"},
        {"text": "Built the estimator that field robots use", "quote": "Built a state estimator for field robots.", "section": "Achievements"}]}

    def test_the_lines_claude_drafts_are_where_you_land(self):
        # #681: focus fell to the page for the whole wait, then to the title above the box, and nothing said it had ended.
        for section, press in (("import_facts", "Draft facts from this"), ("interview", "Draft facts from my answers")):
            with self.subTest(section):
                during, after, in_view, heard, shown = self.drafted(section, press, self.LINES)
                self.assertIn("Claude is reading it", during)
                self.assertEqual(after, "2 lines to look at")
                self.assertTrue(in_view)
                self.assertEqual([said for said in heard if "Claude is reading" not in said], [])  # The focus says it.
                # A quote that's the line itself isn't read twice.
                self.assertEqual(shown.count("From: “"), 1)

    def test_lines_that_share_few_words_are_folded_with_a_way_to_add_each(self):
        loose = [{"text": f"Kept {what} running", "quote": f"I was who they called about {what}.", "section": "Achievements", "warning": ""}
                 for what in ("the rover", "the bench", "the lab")]

        def look(page):
            fold = page.locator(".profile-loose")
            fold.wait_for()
            seen = [fold.locator("summary").inner_text(), fold.locator("button").first.is_visible()]
            fold.locator("summary").focus()
            page.keyboard.press("Enter")
            seen.append(fold.locator("section").nth(1).locator("p, small").all_inner_texts())
            fold.locator("button[aria-label='Add: Kept the bench running']").focus()
            page.keyboard.press("Enter")
            page.wait_for_selector(".profile-suggestions > .going")
            seen += [page.evaluate("() => document.activeElement.value"), fold.locator("summary").inner_text(), fold.locator("button").first.is_visible()]
            page.wait_for_selector(".profile-review:has-text('Kept the bench running')")
            page.locator(".profile-loose button").first.click()
            seen.append(fold.locator("summary").inner_text())
            self.assertEqual(seen, ["3 left out: they share few words with what you said", False,
                                    ["Kept the bench running", "From: “I was who they called about the bench.”"], "Kept the bench running",
                                    "2 left out: they share few words with what you said", True, "1 left out: it shares few words with what you said"])

        def at_once(page):
            # The browser says that a fold opened a moment after it does. A line added before that closed the fold on the rest.
            page.locator(".profile-loose").wait_for()
            left = page.evaluate("""() => {
              const fold = document.querySelector(".profile-loose");
              fold.open = true;
              fold.querySelector("button").click();
              return document.querySelector(".profile-loose").open;
            }""")
            self.assertTrue(left)

        def run(then):
            def draft(page, base):
                page.goto(f"{base}/#profile/import_facts")
                page.wait_for_selector(".profile-main textarea")
                page.fill(".profile-main textarea", "I was who they called about the bench.")
                page.click("button:has-text('Draft facts from this')")
                then(page)
            self.browse(draft)

        suggest = lambda body: {**self.LINES, "loose": list(loose)}
        with mock.patch.dict(server.PROFILE_WRITES, {"/api/profile/suggest-facts": suggest}):
            run(look)
            run(at_once)

    def test_a_draft_that_fails_says_what_to_do(self):
        why = ValueError(factsuggest.REFUSED)
        during, after, _in_view, _heard, shown = self.drafted("import_facts", "Draft facts from this", why)
        self.assertIn("Claude is reading it", during)
        self.assertEqual(after, "Claude's answer couldn't be read, so there's nothing to show. Try again, or write them by hand in Achievements.")
        self.assertIn(after, shown)

    def test_lines_that_come_once_youve_left_say_where_they_are(self):
        def leave(page):
            page.evaluate("() => { location.hash = '#settings'; }")
            page.wait_for_function("() => !$('view-settings').hidden")

        _during, _after, _in_view, _heard, shown = self.drafted("import_facts", "Draft facts from this", self.LINES, leave)
        self.assertEqual(shown, "Import facts has 2 lines to look at.")

    def test_setup_done_names_what_makes_it_run_by_itself(self):
        def look(page, base):
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-hub, .profile-top")
            page.evaluate("() => { profileDone = true; renderProfile(); }")
            page.wait_for_selector(".profile-by-itself")
            return page.inner_text(".profile-by-itself")

        shown = self.browse(look)
        for said in ("Runs every morning by itself", "Notices replies in your mail", "A backup of what it tracks", "Set it up"):
            self.assertIn(said, shown)

    def test_setup_finished_in_the_files_is_said_once_the_page_opens(self):
        # #374: the dashboard's first build, before any page asks, can be what sees the last sections finished by hand.
        finished = {step["id"]: (True, "") for step in profile.STEPS}
        patches = (mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=finished))
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.assertTrue(profile.view()["guide"]["finished"])
        self.assertFalse(workspace.setting_up())

        def look(page, base):
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-setup.done")
            shown = page.inner_text(".profile-setup.done")
            page.get_by_role("button", name="Hide").click()
            page.wait_for_selector(".profile-setup.done", state="detached")
            # Hidden, it stays hidden, here and after a reload.
            page.reload()
            page.wait_for_selector(".profile-hub, .profile-top")
            page.wait_for_timeout(300)
            return shown, page.locator(".profile-setup.done").count()

        shown, after = self.browse(look)
        for said in ("Setup done", "Check the boards now", "Runs every morning by itself"):
            self.assertIn(said, shown)
        self.assertEqual(after, 0)

    def first_steps(self, page, base, last_run, sources, posting=False):
        """To do's first steps for a search with these boards, and a posting you added if asked. The server says them, so
        any of its answers draws the same, however late it comes and whatever the caller presses next (#832)."""
        if posting:
            with closing(store.connect()) as conn:
                postings.add_manual_job(conn, store.load_config(), "Acme", "Data Engineer")
                conn.commit()
        working_out = server._state_now

        def told():
            return {**working_out(), "orders": [], "inbox": [], "last_run": last_run, "sources": sources}

        patcher = mock.patch.object(server.STATE, "_build", told)
        patcher.start()
        self.addCleanup(patcher.stop)
        page.goto(f"{base}/")
        # A reload first draws the state this browser kept, as it was before.
        page.wait_for_function("() => state && !keptAt")
        return page.inner_text("#orders")

    def test_to_do_says_when_no_board_could_be_read_rather_than_blaming_the_filters(self):
        run = {"finished_at": "2026-12-09T12:00:00+00:00", "stats": {"postings": 0, "sources": 1, "new": 0}, "left_out": 0}
        failing = [{"source_key": "greenhouse:acme", "company": "Acme", "last_error": "URLError: <urlopen error timed out>"}]
        mail = {"source_key": "inbox:imap", "company": "Mail", "last_error": ""}

        def look(page, base):
            unread = self.first_steps(page, base, run, [failing[0], mail])
            page.click("#orders button:has-text('Open Sources')")
            page.wait_for_function("() => location.hash === '#sources'")
            # Postings read and all left out is the filters' doing, as before.
            read = {**run, "stats": {**run["stats"], "postings": 40}, "left_out": 40}
            filtered = self.first_steps(page, base, read, [{**failing[0], "last_error": ""}])
            return unread, filtered

        unread, filtered = self.browse(look)
        self.assertIn("couldn't read", unread)
        self.assertNotIn("filters", unread)
        self.assertIn("kept no postings", filtered)
        self.assertIn("Open Roles you want", filtered)

    def test_first_steps_are_read_as_drawn_when_the_servers_answer_comes_in_between(self):
        # #832: a reload draws the kept state and then the server's answer, which redrew the page before it was read.
        run = {"finished_at": "2026-12-09T12:00:00+00:00", "stats": {"postings": 40, "sources": 1, "new": 0}, "left_out": 40}
        cases = (("kept no postings", run, [{"source_key": "greenhouse:acme", "company": "Acme"}]),
                 ("couldn't read the board", {**run, "stats": {**run["stats"], "postings": 0}},
                  [{"source_key": "greenhouse:acme", "company": "Acme", "last_error": "URLError: <urlopen error timed out>"}]),
                 ("Prospects has 1 posting.", run, [], True))

        def look(page, base):
            read = page.inner_text

            def after_an_answer(selector):
                page.evaluate("() => refresh()")
                return read(selector)

            with mock.patch.object(page, "inner_text", after_an_answer):
                return [self.first_steps(page, base, *given) for _said, *given in cases]

        for (said, *_given), shown in zip(cases, self.browse(look), strict=True):
            with self.subTest(said):
                self.assertIn(said, shown)

    def test_to_do_counts_prospects_without_saying_where_they_came_from(self):
        run = {"finished_at": "2026-12-09T12:00:00+00:00", "stats": {"postings": 0, "sources": 0, "new": 0}, "left_out": 0}

        def look(page, base):
            return self.first_steps(page, base, run, [], posting=True)

        shown = self.browse(look)
        self.assertIn("Prospects has 1 posting.", shown)
        self.assertNotIn("board checks", shown)

    def test_a_run_that_cant_start_shows_why_where_you_pressed_it(self):
        def look(page, base):
            page.route("**/api/run", lambda route: route.fulfill(
                status=400, content_type="application/json",
                body='{"error": "Claude Code isn\'t signed in for background use."}'))
            page.on("dialog", lambda dialog: dialog.accept())
            self.first_steps(page, base, {"finished_at": "2026-12-09T12:00:00+00:00",
                                          "stats": {"postings": 0, "sources": 0, "new": 0}, "left_out": 0}, [], posting=True)
            page.click("#orders button:has-text('Run Claude now')")
            page.wait_for_selector("#status-pop:not([hidden])")
            return page.inner_text("#status-pop")

        self.assertIn("isn't signed in", self.browse(look))

    def test_a_save_takes_the_edit_typed_just_before_it(self):
        def look(page, base):
            # A slow preview, so the save comes while the last edit's is still on its way.
            def slow(route):
                page.wait_for_timeout(600)
                route.continue_()
            page.route("**/api/profile/draft", slow)
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector("button:has-text('+ Add a fact')")
            self.add_fact(page, "Cut nightly batch time from 6 hours to 2 hours.")
            page.click(".profile-foot .btn.primary")
            page.wait_for_function("() => !location.hash.endsWith('achievements')", timeout=15000)
            page.unroute_all(behavior="ignoreErrors")

        self.browse(look)
        self.assertIn("Cut nightly batch time from 6 hours to 2 hours.", profile.read("facts"))


    def slow_drafts(self, page, wait=600, refuse=None):
        """Previews that take `wait` ms to come back, so a click lands while one is on its way. From the `refuse`th on,
        each is refused as out of date, as when the files changed since the section was opened."""
        asked = []

        def answer(route):
            asked.append(1)
            page.wait_for_timeout(wait)
            if refuse and len(asked) >= refuse:
                route.fulfill(status=409, content_type="application/json",
                              body='{"error": "The files changed since this section was opened."}')
            else:
                route.continue_()
        page.route("**/api/profile/draft", answer)

    def add_fact(self, page, text):
        page.click("button:has-text('+ Add a fact')")
        # The new fact's box takes the focus a moment after it's drawn.
        page.wait_for_function("() => document.activeElement && document.activeElement.matches('.profile-main textarea[aria-label=Fact]')"
                               " && !document.activeElement.value")
        page.keyboard.type(text)

    def test_a_save_whose_last_preview_fails_stays_put_and_saves_nothing(self):
        def look(page, base):
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector("button:has-text('+ Add a fact')")
            self.slow_drafts(page, 300, refuse=2)
            self.add_fact(page, "Cut nightly batch time from 6 hours to 2 hours.")
            page.wait_for_selector(".profile-review details")  # The first edit's preview is back.
            page.keyboard.type(" Twice.")
            page.click(".profile-foot .btn.primary")
            page.wait_for_selector(".profile-review .callout.bad")
            page.wait_for_timeout(500)
            at = page.evaluate("location.hash")
            page.unroute_all(behavior="ignoreErrors")
            return at

        self.assertEqual(self.browse(look), "#profile/achievements")
        self.assertNotIn("Cut nightly batch time", profile.read("facts"))

    def test_leaving_a_section_right_after_typing_asks_first(self):
        def look(page, base):
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector("button:has-text('+ Add a fact')")
            self.slow_drafts(page)
            asked = []
            page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
            self.add_fact(page, "Cut nightly batch time from 6 hours to 2 hours.")
            page.evaluate("location.hash = '#profile/masters'")
            page.wait_for_timeout(1500)
            page.unroute_all(behavior="ignoreErrors")
            return asked

        asked = self.browse(look)
        self.assertTrue(asked and "Leave without saving?" in asked[0], asked)

    def test_discard_isnt_undone_by_the_preview_still_on_its_way(self):
        def look(page, base):
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector("button:has-text('+ Add a fact')")
            self.slow_drafts(page)
            self.add_fact(page, "Cut nightly batch time from 6 hours to 2 hours.")
            page.wait_for_selector(".profile-review details")
            page.keyboard.type(" Twice.")
            page.click(".profile-foot button:has-text('Discard')")
            page.wait_for_timeout(1500)
            pending = page.evaluate("profilePending")
            page.unroute_all(behavior="ignoreErrors")
            return pending

        self.assertIsNone(self.browse(look))

    def test_save_changes_outside_setup_takes_a_press_right_after_the_first_edit(self):
        workspace.finish_setup()

        def look(page, base):
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector("button:has-text('+ Add a fact')")
            self.slow_drafts(page)
            self.add_fact(page, "Cut nightly batch time from 6 hours to 2 hours.")
            self.assertTrue(page.is_enabled(".profile-foot button:has-text('Save changes')"))
            page.click(".profile-foot button:has-text('Save changes')", timeout=2000)
            page.wait_for_selector(".toast, [role=status]:has-text('Saved')", timeout=10000)
            page.unroute_all(behavior="ignoreErrors")

        self.browse(look)
        self.assertIn("Cut nightly batch time from 6 hours to 2 hours.", profile.read("facts"))


    # What the footer offers once a section's first preview is in, and that the form fits its column.
    def foot_after_load(self, section):
        def look(page, base):
            page.goto(f"{base}/#profile/{section}")
            page.wait_for_selector(".profile-foot .btn")
            # Off limits and Companies to watch send their form once when drawn; the footer must settle after it.
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(300)
            buttons = page.eval_on_selector_all(".profile-foot button", "bs => bs.filter((b) => !b.hidden).map((b) => b.textContent)")
            return buttons
        return self.browse(look)

    def test_an_optional_section_with_nothing_changed_offers_skip(self):
        buttons = self.foot_after_load("offlimits")
        self.assertNotIn("Discard", buttons)
        self.assertIn("Skip for now", buttons)

    def test_a_required_section_with_nothing_changed_offers_continue(self):
        buttons = self.foot_after_load("companies")
        self.assertNotIn("Discard", buttons)
        self.assertIn("Continue", buttons)

    def test_work_history_rows_fit_beside_the_preview(self):
        self.facts("## Timeline\n", "## Timeline\n- **Northwind Traders,** Senior Data Engineer, Springfield, IL, Mar 2021 – Present\n")

        def look(page, base):
            covered = {}
            for width in (1101, 1180, 1300, 1366):
                page.set_viewport_size({"width": width, "height": 900})
                page.goto(f"{base}/#profile/history")
                page.wait_for_selector(".profile-role input")
                covered[width] = page.evaluate("""() => {
                    const main = document.querySelector('.profile-main').getBoundingClientRect();
                    const outside = (e, box) => e.getBoundingClientRect().right > box.getBoundingClientRect().right + 1;
                    return [...document.querySelectorAll('.profile-main button, .profile-main input')]
                      .filter((e) => e.offsetParent && (e.getBoundingClientRect().right > main.right + 1
                        || (e.closest('.profile-employer') && outside(e, e.closest('.profile-employer'))))).length; }""")
            return covered

        self.assertEqual(self.browse(look), {1101: 0, 1180: 0, 1300: 0, 1366: 0})


if __name__ == "__main__":
    unittest.main()
