"""The gaps list is worked out once until the notes, facts.md or an answer change, so a page that asks for it twice
waits for it once, and it's never an old answer. A Profile section says it's loading from the press."""
import json
import os
import threading
import time
import unittest
import unittest.mock as mock

import support

from pyrite import gaps, server, store
from test_add_boxes import OnProfile
from test_gaps import NOTES, Workspace


class WorkedOutOnce(Workspace):
    def view(self):
        return gaps.view(self.conn)

    def counted(self):
        patcher = mock.patch.object(gaps, "group", side_effect=gaps.group)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def notes(self, folder, text):
        """Writes a folder's notes, leaving their time as it was, as a copy or a sync can."""
        path = self.root / folder / "notes.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        before = path.stat() if path.exists() else None
        path.write_text(text, encoding="utf-8", newline="\n")
        if before:
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

    def test_asking_again_works_nothing_out_again(self):
        self.save({"id": "rust", "answer": "no"})
        first = self.view()
        worked = self.counted()
        self.assertEqual(self.view(), first)
        server._profile_page()
        server.build_state(self.conn, support.CFG)
        self.assertEqual(worked.call_count, 0)

    def test_every_change_is_seen(self):
        rust = lambda: next(g for g in self.view()["groups"] if "rust" in g["id"])
        read = self.view()["applications"]
        self.notes("applications/2026-12-hooli-firmware-lead", NOTES)
        self.assertEqual((rust()["state"], rust()["count"]), ("open", 3))
        # The same length, written at the same time.
        self.notes("applications/2026-12-hooli-firmware-lead", NOTES.replace("Hands-on Rust", "Hands-on Perl"))
        self.assertEqual(rust()["count"], 2)
        gaps._save_answers([{"id": "rust", "label": "Rust", "answer": "partial", "at": store.now(), "lines": [], "keys": [["rust"]]}])
        self.assertEqual((rust()["state"], rust()["size"]), ("answered", "partial"))
        gaps._save_answers([])
        self.assertEqual(rust()["state"], "open")
        facts = self.root / "profile" / "facts.md"
        facts.write_text(facts.read_text(encoding="utf-8") + "\n## Unsupported\n\n- Rust\n", encoding="utf-8", newline="\n")
        self.assertEqual((rust()["state"], rust()["unsupported"]), ("unsupported", "Rust"))
        (self.root / "applications/2026-12-hooli-firmware-lead/notes.md").unlink()
        self.assertEqual(self.view()["applications"], read)

    def test_where_each_job_stands_and_when_its_notes_were_written_are_read_each_time(self):
        self.save({"id": "rust", "answer": "no"})
        rust = lambda: next(g for g in self.view()["groups"] if g["id"] == "rust")
        globex = lambda: next(m for m in rust()["members"] if m["job_id"] == self.globex)
        self.assertEqual((globex()["status"], globex()["sent"], rust()["raised_again"]), ("needs_fix", False, False))
        worked = self.counted()
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.globex))
        self.assertEqual((globex()["status"], globex()["sent"]), ("applied", True))
        notes = self.root / globex()["folder"] / "notes.md"
        os.utime(notes, (time.time() + 86400,) * 2)  # From now: the copy's own day is the checkout's.
        self.assertTrue(rust()["raised_again"])
        self.assertEqual(worked.call_count, 0)

    def test_what_a_caller_does_to_its_answer_stays_with_it(self):
        self.save({"id": "rust", "answer": "no"})
        first = self.view()
        before = json.dumps(first)
        for g in first["groups"]:
            g["label"] = "Changed"
            g["members"].clear()
            g["kinds"].clear()
            if g["answer"]:
                g["answer"].clear()
        self.assertEqual(json.dumps(self.view()), before)

    def test_threads_asking_together_wait_for_one_answer(self):
        self.notes("applications/2026-12-hooli-firmware-lead", NOTES)
        worked = self.counted()
        together, seen = threading.Barrier(6), []

        def ask():
            together.wait()
            seen.append(gaps.view())
        asking = [threading.Thread(target=ask) for _ in range(6)]
        for each in asking:
            each.start()
        for each in asking:
            each.join()
        self.assertEqual((len(seen), worked.call_count), (6, 1))
        self.assertTrue(all(each == seen[0] for each in seen))

    def test_an_answer_begun_before_a_change_is_never_given_after_it(self):
        begun, go_on = threading.Event(), threading.Event()
        group, seen = gaps.group, {}

        def slowly(found):
            if not begun.is_set():
                begun.set()
                go_on.wait()
            return group(found)
        hooli = "applications/2026-12-hooli-firmware-lead"
        self.notes(hooli, NOTES.replace("Travel.", "Juggling."))
        with mock.patch.object(gaps, "group", side_effect=slowly):
            old = threading.Thread(target=lambda: seen.update(old=gaps.view()))
            old.start()
            begun.wait()
            self.notes(hooli, NOTES.replace("Travel.", "Forklifts."))
            new = threading.Thread(target=lambda: seen.update(new=gaps.view()))
            new.start()
            go_on.set()
            old.join()
            new.join()
        for found in (seen["new"], gaps.view()):
            names = {g["name"] for g in found["groups"]}
            self.assertIn("Forklifts", names)
            self.assertNotIn("Juggling", names)


class SaysItsLoading(OnProfile):
    def test_a_press_shows_the_section_it_opens_before_the_answer_comes(self):
        def look(page, go):
            go("basics")
            shown = lambda: page.evaluate("""() => ({
                name: (document.querySelector('.profile-stage h2') || {}).textContent,
                marked: (document.querySelector('.profile-rail .current') || {}).textContent,
                loading: document.querySelector('#profile-view').textContent.includes('Loading…'),
                form: Boolean(document.querySelector('.profile-work'))})""")
            left = lambda what: page.get_by_text(what, exact=True).last.bounding_box()["x"]
            held = support.Held(page, "**/api/profile")
            page.evaluate("() => { location.hash = '#profile/skills'; }")
            held.out()
            before = {**shown(), "in line": left("Loading…") == left(shown()["name"])}
            held.go()
            page.wait_for_selector(".profile-work")
            after = shown()
            held = support.Held(page, "**/api/profile")
            page.evaluate("() => { location.hash = '#profile'; }")
            held.out()
            hub = shown()
            held.go()
            page.wait_for_selector("#profile-view .profile-group, #profile-view .panel")
            return before, after, hub, page.evaluate("() => document.activeElement.tagName")

        before, after, hub, _ = self.browse(look)
        self.assertIn(after["name"], before["marked"])
        self.assertEqual({**before, "marked": ""}, {"name": after["name"], "marked": "", "loading": True, "form": False, "in line": True})
        self.assertEqual((after["loading"], after["form"]), (False, True))
        self.assertEqual((hub["loading"], hub["form"]), (True, False))

    def test_so_does_the_first_look_at_profile(self):
        def look(page, go):
            go("basics")
            page.evaluate("() => { location.hash = '#todo'; }")
            page.reload()
            page.wait_for_function("() => typeof state !== 'undefined' && state && state.jobs")
            held = support.Held(page, "**/api/profile")
            page.evaluate("() => { location.hash = '#profile'; }")
            held.out()
            said = page.inner_text("#profile-view")
            held.go()
            return said
        self.assertEqual(self.browse(look), "Loading…")


if __name__ == "__main__":
    unittest.main()
