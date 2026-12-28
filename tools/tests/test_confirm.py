"""Confirming with a code: what counts as loosening the fact check, the code's rules, the notification that carries it,
and the dashboard's saves that ask for it."""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import tomllib
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from pyrite import cli, confirm, notify, profile, server, store, tomledit

EXAMPLE_PROFILE = store.EXAMPLE_ROOT / "profile"


class Workspace(unittest.TestCase):
    """A fresh copy of the example's profile, with notifications caught instead of shown."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(EXAMPLE_PROFILE, self.root / "profile")
        self.sent: list[str] = []
        self.titles: list[str] = []
        self.delivered = True

        def fake_send(title, body, code_id):
            self.titles.append(title)
            self.sent.append(body)
            return self.delivered

        for patcher in (
            mock.patch.object(store, "ROOT", self.root),
            mock.patch.object(store, "IS_EXAMPLE", False),
            mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
            mock.patch.object(notify, "send_code", fake_send),
            # As on Windows, where the notification carries the code. Elsewhere it only says one is waiting.
            mock.patch.object(notify, "private", return_value=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        confirm._pending = None
        confirm._asked.clear()
        self.addCleanup(confirm._asked.clear)

    def code(self) -> str:
        """The code from the last notification, which its title carries."""
        found = re.fullmatch(r"Pyrite code: (\d{3}) (\d{3})", self.titles[-1])
        assert found, self.titles[-1]
        return found[1] + found[2]

    def config_with(self, table, key, value, literal=True):
        return tomledit.set_value(profile.read("config"), table, key, value, literal=literal)


class Loosening(Workspace):
    def test_approving_a_term_loosens_and_removing_one_doesnt(self):
        terms = profile.read("terms")
        self.assertEqual(confirm.loosening("terms", terms, terms + "Kubernetes\n"), ["approve “Kubernetes” for every draft"])
        without = re.sub(r"(?m)^FreeRTOS\r?\n", "", terms)
        self.assertNotEqual(without, terms)
        self.assertEqual(confirm.loosening("terms", terms, without), [])
        self.assertEqual(confirm.loosening("terms", terms, terms + "# just a comment\n"), [])
        # Several terms to a line: only the new word is named.
        self.assertEqual(confirm.loosening("terms", "Git GitHub\n", "Git GitHub, Rust\n"), ["approve “Rust” for every draft"])
        self.assertEqual(confirm.loosening("terms", "Git GitHub\n", "GitHub\nGit\n"), [])

    def test_a_commented_term_approves_nothing_so_needs_no_code(self):
        # The assay reads a line starting with # as a comment, so it approves nothing, however it's written.
        terms = profile.read("terms")
        for line in ("# Zigbee", "#Zigbee", "   # Zigbee, Thread"):
            with self.subTest(line):
                self.assertEqual(confirm.loosening("terms", terms, f"{terms}{line}\n"), [])
        # Commenting a term out takes it away. Taking the # off again approves it, so that asks.
        self.assertEqual(confirm.loosening("terms", "Zigbee\n", "# Zigbee\n"), [])
        self.assertEqual(confirm.loosening("terms", "# Zigbee\n", "Zigbee\n"), ["approve “Zigbee” for every draft"])

    def test_taking_an_item_off_do_not_use_loosens_and_other_edits_dont(self):
        # A Windows checkout has CRLF line endings, so both kinds are checked whatever this one has.
        lf = profile.read("facts").replace("\r\n", "\n")
        for eol in ("\n", "\r\n"):
            facts = lf.replace("\n", eol)
            self.assertEqual(confirm.loosening("facts", facts, facts.replace(f"- Customer names{eol}", "")),
                             ["take “Customer names” off “Do not use” in facts.md"], repr(eol))
            added = facts.replace(f"## Do not use{eol}", f"## Do not use{eol}- Project X{eol}")
            self.assertEqual(confirm.loosening("facts", facts, added), [], repr(eol))
            self.assertEqual(confirm.loosening("facts", facts, facts.replace("Hired 4 engineers", "Hired 5 engineers")), [])

    def test_the_guard_settings_that_loosen(self):
        config = profile.read("config")
        guard = tomllib.loads(config)["guard"]
        cases = [
            ("forbidden", [p for p in guard["forbidden"] if p != "Bluebird"], "unblock the never mention pattern “Bluebird”"),
            ("forbidden", ["Bluebyrd" if p == "Bluebird" else p for p in guard["forbidden"]], "unblock the never mention pattern “Bluebird”"),
            ("unsupported", guard["unsupported"][1:], "unblock the haven't done pattern “ISO 26262”"),
            ("disclaimers", [*guard["disclaimers"], "\\bformerly\\b"], "excuse a claim"),
            ("approved_sources", [*guard["approved_sources"], "profile/anything.md"], "trust “profile/anything.md”"),
            ("heading_source", "profile/other.md", "match every draft's headings"),
            ("ordinary_words", [*guard["ordinary_words"], "kubernetes"], "stop questioning the word “kubernetes”"),
            ("headline_titles", ["Staff Robotics Engineer"], "let a resume's headline call you “Staff Robotics Engineer”"),
            ("headline_titles", "Staff Robotics Engineer", "let a resume's headline call you “Staff Robotics Engineer”"),
            ("max_resume_pages", 3, "allow a resume of 3 pages"),
        ]
        for key, value, phrase in cases:
            found = confirm.loosening("config", config, self.config_with("guard", key, value))
            self.assertTrue(any(phrase in f for f in found), (key, found))
        for key, value in (("forbidden", [*guard["forbidden"], "Nimbus"]), ("unsupported", [*guard["unsupported"], "SLAM"]),
                           ("max_resume_pages", 1)):
            self.assertEqual(confirm.loosening("config", config, self.config_with("guard", key, value)), [], key)
        self.assertEqual(confirm.loosening("config", config, self.config_with("workday", "autofill", True)), ["turn on Workday autofill"])
        on = self.config_with("workday", "autofill", True)
        self.assertEqual(confirm.loosening("config", on, config), [])

    def test_a_word_boundary_reads_the_same_in_either_quotes(self):
        # Pyrite reads "\b" in double quotes as written, so doctor's "\\b" form changes nothing to confirm (#407).
        old = '[candidate]\nname = "Alex"\n[guard]\nforbidden = ["\\bhives?\\b"]\ndisclaimers = ["n\'t\\b"]\n'
        for new in ('[candidate]\nname = "Alex"\n[guard]\nforbidden = ["\\\\bhives?\\\\b"]\ndisclaimers = ["n\'t\\\\b"]\n',
                    "[candidate]\nname = \"Alex\"\n[guard]\nforbidden = ['\\bhives?\\b']\ndisclaimers = [\"n't\\b\"]\n"):
            self.assertEqual(tomllib.loads(new)["guard"]["forbidden"], ["\\bhives?\\b"], new)
            self.assertEqual(confirm.loosening("config", old, new), [], new)
            self.assertEqual(confirm.loosening("config", new, old), [], new)
        found = confirm.loosening("config", old, old.replace('["n\'t\\b"]', '["n\'t\\b", "\\bmaybe\\b"]'))
        self.assertEqual(found, ["let “\\bmaybe\\b” excuse a claim as a denial"])
        # A byte order mark, as Notepad saves one, doesn't make the file read as empty.
        self.assertEqual(confirm.loosening("config", "\ufeff" + old, "\ufeff" + old.replace('"\\bhives?\\b"', "")),
                         ["unblock the never mention pattern “\\bhives?\\b”"])

    def without_pattern(self, name: str, mark: str = "") -> None:
        """search.toml with the forbidden pattern for one "Do not use" name taken out, so the name alone blocks it."""
        config = profile.read("config")
        guard = tomllib.loads(config)["guard"]
        updated = self.config_with("guard", "forbidden", [p for p in guard["forbidden"] if p != name])
        (self.root / "profile" / "search.toml").write_text(mark + updated, encoding="utf-8", newline="")

    def stating(self, line: str) -> tuple[str, str]:
        """facts.md as it is, and with a line added under Leadership, in the file's own line endings."""
        facts = profile.read("facts")
        eol = "\r\n" if "\r\n" in facts else "\n"
        changed = facts.replace(f"## Leadership{eol}", f"## Leadership{eol}{line}{eol}")
        self.assertNotEqual(changed, facts)
        return facts, changed

    BLUEBIRD = "let drafts use “Bluebird”, which facts.md lists under “Do not use”"

    def test_stating_a_do_not_use_name_in_a_source_loosens(self):
        # A name under "Do not use" with no pattern is blocked only while no source states it, so a line that states it
        # lets drafts use it. That's taking it off the list in all but name, so it asks for a code as that does (#272).
        self.without_pattern("Bluebird")
        facts, stated = self.stating("- Led the Bluebird firmware release")
        self.assertEqual(confirm.summary({"facts": stated}, {"facts": facts}), [self.BLUEBIRD])
        for key in ("resume", "letter"):
            text = profile.read(key)
            with self.subTest(key):
                self.assertEqual(confirm.summary({key: text + "\nShipped the Bluebird release.\n"}, {key: text}), [self.BLUEBIRD])
        # Stated in two files in one save, it's named once.
        resume = profile.read("resume")
        self.assertEqual(confirm.summary({"facts": stated, "resume": resume + "\nBluebird.\n"}, {"facts": facts, "resume": resume}),
                         [self.BLUEBIRD])
        # Other edits, and a name a pattern still blocks, need nothing.
        self.assertEqual(confirm.summary({"facts": facts.replace("Hired 4 engineers", "Hired 5 engineers")}, {"facts": facts}), [])
        _, falconer = self.stating("- Worked on Falconer")
        self.assertEqual(confirm.summary({"facts": falconer}, {"facts": facts}), [])
        # Taking it off the list says so once, as before, not twice.
        gone = facts.replace("- Internal names: Bluebird, Falconer, the Hive", "- Internal names: Falconer, the Hive")
        self.assertNotEqual(gone, facts)
        self.assertEqual(confirm.summary({"facts": gone}, {"facts": facts}),
                         ["take “Internal names: Bluebird, Falconer, the Hive” off “Do not use” in facts.md"])

    def test_a_term_is_blocked_by_a_rule_as_a_draft_is(self):
        # A percentage is the same however the rule writes it, and an exception it makes holds in every spelling.
        for pattern, term, blocks in ((r"margin of 35 percent", "margin of 35%", True), (r"margin of 35%", "margin of 35-percent", True),
                                      (r"margin of 35%", "margin of 34%", False), (r"by (?!12\b)\d+\s?(?:%|percent)", "by 12%", False),
                                      (r"by (?!12\b)\d+\s?(?:%|percent)", "by 15%", True), (r"margin (", "margin (", False), ("Bluebird", "bluebird", True)):
            with self.subTest(pattern, term=term):
                self.assertEqual(confirm._blocks([pattern], term), blocks)

    def test_a_search_toml_with_a_byte_order_mark_is_read_as_pyrite_reads_it(self):
        # Notepad and Windows PowerShell 5.1 write one. Read as plain UTF-8 the file wouldn't parse, and nothing would ask.
        self.without_pattern("Bluebird", mark="\ufeff")
        facts, stated = self.stating("- Led the Bluebird firmware release")
        self.assertEqual(confirm.summary({"facts": stated}, {"facts": facts}), [self.BLUEBIRD])

    def test_every_other_way_of_unblocking_a_listed_name_asks_too(self):
        self.without_pattern("Bluebird")
        facts = profile.read("facts")
        config = profile.read("config")
        eol = "\r\n" if "\r\n" in facts else "\n"
        item = "- Internal names: Bluebird, Falconer, the Hive"
        guard = tomllib.loads(config)["guard"]
        cases = {
            # The list rearranged, so the assay no longer reads the name as listed.
            "commented out": {"facts": facts.replace(item, f"<!-- {item} -->")},
            "under another heading": {"facts": facts.replace(f"## Do not use{eol}", f"## Do not use{eol}# Notes{eol}")},
            # A pattern that only matches the list's own line, so the name counts as guarded and nothing blocks it.
            "a pattern that misses it": {"config": self.config_with("guard", "forbidden", [*guard["forbidden"], "Bluebird(?=, Falconer)"])},
            "made part of your name": {"config": self.config_with("candidate", "name", "Alex Bluebird Rivera", literal=False)},
            "its source no longer trusted": {"config": self.config_with(
                "guard", "approved_sources", [s for s in guard["approved_sources"] if s != "profile/facts.md"])},
        }
        for what, changes in cases.items():
            with self.subTest(what):
                current = {key: profile.read(key) for key in changes}
                found = confirm.summary(changes, current)
                self.assertTrue(any("Bluebird" in phrase for phrase in found), found)

    def test_a_name_stated_across_two_files_in_one_save_asks(self):
        # The assay reads the sources as one text, so a hyphenated name can be split over the end of one and the start
        # of the next. Each file alone states nothing.
        self.without_pattern("Bluebird")
        facts = profile.read("facts")
        eol = "\r\n" if "\r\n" in facts else "\n"
        listed = facts.replace(f"## Do not use{eol}", f"## Do not use{eol}- Hawk-Eye{eol}")
        (self.root / "profile" / "facts.md").write_text(listed, encoding="utf-8", newline="")
        resume, letter = profile.read("resume"), profile.read("letter")
        changes = {"resume": resume.rstrip() + "\nWorked with Hawk", "letter": "Eye was fine.\n" + letter}
        self.assertTrue(any("Hawk-Eye" in phrase for phrase in confirm.summary(changes, {"resume": resume, "letter": letter})))

    def test_a_source_written_another_way_in_search_toml_is_still_checked(self):
        self.without_pattern("Bluebird")
        config = profile.read("config")
        sources = ["./profile/facts.md" if s == "profile/facts.md" else "./profile/resume.md" if s == "profile/resume.md" else s
                   for s in tomllib.loads(config)["guard"]["approved_sources"]]
        (self.root / "profile" / "search.toml").write_text(self.config_with("guard", "approved_sources", sources),
                                                         encoding="utf-8", newline="")
        resume = profile.read("resume")
        self.assertEqual(confirm.summary({"resume": resume + "\nBluebird.\n"}, {"resume": resume}), [self.BLUEBIRD])

    def test_a_save_that_states_a_do_not_use_name_asks_for_a_code(self):
        self.without_pattern("Bluebird")
        facts, stated = self.stating("- Led the Bluebird firmware release")
        with self.assertRaises(confirm.CodeNeeded):
            confirm.require({"facts": stated}, {"facts": facts}, {"facts": profile.version(facts)})
        self.assertIn("Bluebird", self.sent[-1])

    def test_allowed_hosts_can_only_be_changed_in_the_file(self):
        config = profile.read("config")
        changed = self.config_with("dashboard", "allowed_hosts", ["tower"])
        self.assertIn("only be changed in the file", confirm.file_only("config", config, changed))
        with self.assertRaises(ValueError):
            confirm.require({"config": changed}, {"config": config}, {})
        self.assertEqual(self.sent, [])


class Codes(Workspace):
    def setUp(self):
        super().setUp()
        self.terms = profile.read("terms")
        self.change = {"terms": self.terms + "Kubernetes\n"}
        self.current = {"terms": self.terms}
        self.based_on = {"terms": profile.version(self.terms)}

    def ask(self, change=None) -> str:
        with self.assertRaises(confirm.CodeNeeded) as caught:
            confirm.require(change or self.change, self.current, self.based_on)
        return caught.exception.payload["request_id"]

    def test_a_change_that_loosens_nothing_needs_no_code(self):
        without = re.sub(r"(?m)^Git\r?\n", "", self.terms)
        self.assertNotEqual(without, self.terms)
        confirm.require({"terms": without}, self.current, self.based_on)
        self.assertEqual(self.sent, [])

    def test_the_notification_names_the_change_and_the_right_code_works_once(self):
        request_id = self.ask()
        # The title carries the code. The text says where to type it and what it confirms, and that closing decides
        # nothing, since the notification itself has no way to accept or refuse.
        self.assertRegex(self.titles[0], r"^Pyrite code: \d{3} \d{3}$")
        self.assertEqual(self.sent[0], "Didn't ask? Close this, and nothing changes. To approve “Kubernetes” for every "
                                       "draft, type it into the Pyrite dashboard within 2 minutes.")
        self.assertEqual(confirm.waiting()["code"], self.code())
        confirm.require(self.change, self.current, self.based_on, request_id, self.code())
        self.assertIsNone(confirm.waiting())
        with self.assertRaises(confirm.CodeError):
            confirm.require(self.change, self.current, self.based_on, request_id, self.code())

    def test_spaces_in_a_typed_code_dont_matter(self):
        request_id = self.ask()
        confirm.require(self.change, self.current, self.based_on, request_id, f" {self.code()[:3]} {self.code()[3:]} ")

    def test_wrong_codes_count_down_and_the_fifth_ends_it(self):
        request_id = self.ask()
        wrong = "000000" if self.code() != "000000" else "111111"
        for left in (4, 3, 2, 1):
            with self.assertRaisesRegex(confirm.CodeError, f"{left} tr"):
                confirm.require(self.change, self.current, self.based_on, request_id, wrong)
        with self.assertRaisesRegex(confirm.CodeError, "Too many wrong codes"):
            confirm.require(self.change, self.current, self.based_on, request_id, wrong)
        with self.assertRaises(confirm.CodeError):
            confirm.require(self.change, self.current, self.based_on, request_id, self.code())

    def test_a_code_expires(self):
        request_id = self.ask()
        later = confirm.time.time() + confirm.LIFETIME_SECONDS + 1
        with mock.patch.object(confirm.time, "time", return_value=later), self.assertRaisesRegex(confirm.CodeError, "expired"):
            confirm.require(self.change, self.current, self.based_on, request_id, self.code())

    def test_a_code_only_confirms_the_change_it_was_sent_for(self):
        request_id = self.ask()
        other = {"terms": self.terms + "Rust\n"}
        with self.assertRaisesRegex(confirm.CodeError, "different change"):
            confirm.require(other, self.current, self.based_on, request_id, self.code())
        # It's spent, so it can't be used for the first change either.
        with self.assertRaises(confirm.CodeError):
            confirm.require(self.change, self.current, self.based_on, request_id, self.code())

    def test_a_new_code_replaces_the_old_one(self):
        first_id = self.ask()
        first_code = self.code()
        second = confirm.resend(first_id)
        self.assertNotEqual(second["request_id"], first_id)
        with self.assertRaises(confirm.CodeError):
            confirm.require(self.change, self.current, self.based_on, first_id, first_code)
        confirm.require(self.change, self.current, self.based_on, second["request_id"], self.code())

    def test_cancelling_ends_the_code(self):
        request_id = self.ask()
        confirm.cancel(request_id)
        self.assertIsNone(confirm.waiting())
        with self.assertRaises(confirm.CodeError):
            confirm.require(self.change, self.current, self.based_on, request_id, self.code())

    @unittest.skipIf(os.name == "nt", "Windows has no POSIX modes")
    def test_the_code_file_is_made_readable_only_by_this_account(self):
        # Made that way, not narrowed afterwards, so there's no moment when another account could read it. With the
        # umask letting everything through and chmod doing nothing, only how it's created decides.
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        with mock.patch("os.chmod"):
            self.ask()
        path = store.ROOT / "data" / "confirm-code.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(confirm.waiting()["code"], self.code())
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["confirm-code.json"])  # Nothing left half-made.

    def test_a_notification_that_goes_through_the_command_line_doesnt_carry_the_code(self):
        # notify-send and osascript take their text as arguments, which any account on the computer can list, so the
        # notification only says a code is waiting, and `pyrite code` shows it, with what it's for.
        with mock.patch.object(notify, "private", return_value=False), \
                self.assertRaises(confirm.CodeNeeded) as caught:
            confirm.require(self.change, self.current, self.based_on)
        payload = caught.exception.payload
        self.assertFalse(payload["shows_code"])
        code = confirm.waiting()["code"]
        shown = self.titles[0] + "\n" + self.sent[0]
        for secret in (code, f"{code[:3]} {code[3:]}", "Kubernetes"):
            self.assertNotIn(secret, shown)
        # No `pyrite` command is on the PATH of someone who starts Pyrite from its launcher, so both the notification
        # and the page give the command that runs this copy (#299).
        self.assertIn(f"Run `{store.command_line('code')}` in a terminal", self.sent[0])
        self.assertEqual(payload["code_command"], store.command_line("code"))
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('current.code_command || "pyrite code"', script)
        self.assertIn('inNotification ? "Code from the notification" : "Code from the terminal"', script)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["code"])
        self.assertIn(f"{code[:3]} {code[3:]}", out.getvalue())
        self.assertIn("Kubernetes", out.getvalue())
        confirm.require(self.change, self.current, self.based_on, payload["request_id"], code)

    def test_too_many_requests_are_refused(self):
        for _ in range(confirm.REQUESTS_PER_WINDOW):
            self.ask()
        with self.assertRaisesRegex(confirm.CodeError, "Too many codes"):
            confirm.require(self.change, self.current, self.based_on)
        self.assertEqual(len(self.sent), confirm.REQUESTS_PER_WINDOW)

    def test_a_failed_notification_says_so_and_pyrite_code_still_shows_it(self):
        self.delivered = False
        with self.assertRaises(confirm.CodeNeeded) as caught:
            confirm.require(self.change, self.current, self.based_on)
        self.assertFalse(caught.exception.payload["sent"])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["code"])
        self.assertIn(f"{self.code()[:3]} {self.code()[3:]}", out.getvalue())
        self.assertIn("approve “Kubernetes”", out.getvalue())
        self.assertIn("Type it into the dashboard", out.getvalue())

    def test_a_change_with_several_parts_names_the_first_and_counts_the_rest(self):
        self.ask({"terms": self.terms + "Kubernetes\nRust\nZigbee\n"})
        self.assertIn("To approve “Kubernetes” for every draft, and make 2 more changes to what drafts may say, ", self.sent[0])

    def test_pyrite_code_with_nothing_waiting(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["code"])
        self.assertIn("No code is waiting", out.getvalue())


class Notification(unittest.TestCase):
    BODY = "-rf $(whoami) `calc` '; Remove-Item C:\\ \"<toast>"

    def test_on_windows_the_text_travels_in_the_environment_not_the_command(self):
        with mock.patch.object(notify.shutil, "which", return_value="powershell.exe"):
            command, env = notify._windows(notify.WINDOWS_SCRIPT, title="Pyrite", body=self.BODY)
        self.assertNotIn(self.BODY, " ".join(command) + notify.decoded(command))
        self.assertEqual(env["PYRITE_NOTIFY_BODY"], self.BODY)
        self.assertIn("-EncodedCommand", command)

    def test_on_windows_the_one_button_closes_the_toast_and_says_so(self):
        # A reminder toast stays up until closed only if it has a button, so there's one, and it's labelled Close:
        # Dismiss read as turning the change down, and closing the notice decides nothing.
        self.assertEqual((notify.WINDOWS_CLOSE_LABEL, notify.WINDOWS_CLOSE_ALL_LABEL), ("Close", "Close all"))
        self.assertIn("scenario='reminder'", notify.WINDOWS_SCRIPT)
        self.assertIn("content='$close' arguments='dismiss' activationType='system'", notify.WINDOWS_SCRIPT)
        self.assertNotIn("Dismiss", notify.WINDOWS_SCRIPT)

    def test_on_linux_the_text_is_an_argument_after_the_options_end(self):
        with mock.patch.object(notify.sys, "platform", "linux"), mock.patch.object(notify.shutil, "which", return_value="/usr/bin/notify-send"):
            command, _ = notify._command("Pyrite", self.BODY)
        self.assertEqual(command[-3:], ["--", "Pyrite", self.BODY])

    def test_on_macos_the_text_travels_in_the_environment_not_the_command(self):
        # So the code can go in the notification there too (#299).
        with mock.patch.object(notify.sys, "platform", "darwin"), mock.patch.object(notify.shutil, "which", return_value="/usr/bin/osascript"):
            command, env = notify._command("Pyrite code: 123 456", self.BODY)
        self.assertEqual(command, ["/usr/bin/osascript", "-e", notify.MAC_SCRIPT])
        self.assertEqual((env["PYRITE_NOTIFY_TITLE"], env["PYRITE_NOTIFY_BODY"]), ("Pyrite code: 123 456", self.BODY))
        for name in ("TITLE", "BODY"):
            read = notify.MAC_READ.format(name)
            # The script asks a shell for each, as an AppleScript string, and nothing of the text is in it.
            self.assertIn('do shell script "' + read.replace('"', '\\"') + '"', notify.MAC_SCRIPT)
            if shutil.which("sh"):
                # The shell hands the text over as it is, without running anything in it.
                shown = subprocess.run(["sh", "-c", read], env=env, capture_output=True, text=True, check=True).stdout
                self.assertEqual(shown, env[f"PYRITE_NOTIFY_{name}"])
        self.assertNotIn("123 456", notify.MAC_SCRIPT)

    def test_only_linux_puts_the_text_on_the_command_line(self):
        for platform, private in (("win32", True), ("linux", False), ("darwin", True)):
            with mock.patch.object(notify.sys, "platform", platform):
                self.assertEqual(notify.private(), private, platform)

    @unittest.skipIf(os.name == "nt", "Quoted for the Command Prompt there")
    def test_the_command_to_type_runs_this_copy_and_survives_the_shell(self):
        python, code_root = "/opt/my tools/bin/python3", Path("/srv/it's pyrite")
        with mock.patch.object(store.sys, "executable", python), mock.patch.object(store, "CODE_ROOT", code_root):
            typed = store.command_line("code")
        self.assertEqual(shlex.split(typed), [python, str(code_root / "tools" / "pyrite.py"), "code"])

    def test_with_no_way_to_notify_it_reports_false(self):
        with mock.patch.object(notify.shutil, "which", return_value=None):
            self.assertFalse(notify.send_code("Pyrite", "x", "id"))
        with mock.patch.dict(os.environ, {notify.QUIET: ""}), mock.patch.object(notify.shutil, "which", return_value="x"), \
                mock.patch.object(notify.subprocess, "run", side_effect=OSError("gone")):
            self.assertFalse(notify.send_code("Pyrite", "x", "id"))


class OverHttp(Workspace):
    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path, body=None):
        url = f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_approving_a_term_on_the_profile_tab_waits_for_the_code(self):
        status, view = self.call("/api/profile")
        self.assertEqual(status, 200)
        body = {"changes": {"terms": profile.read("terms") + "Kubernetes\n"}, "based_on": view["versions"], "reason": "Approve"}
        status, data = self.call("/api/profile", body)
        self.assertEqual((status, data["changes"]), (428, ["approve “Kubernetes” for every draft"]))
        self.assertNotIn("Kubernetes", profile.read("terms"))
        status, data = self.call("/api/profile", {**body, "request_id": data["request_id"], "code": "not it"})
        self.assertEqual((status, data.get("code_failed")), (403, True))
        status, data = self.call("/api/profile", {**body, "request_id": confirm._pending["id"], "code": self.code()})
        self.assertEqual(status, 200)
        self.assertIn("Kubernetes", data["terms"])
        self.assertEqual(data["history"][0]["reason"], "Approve")

    def test_a_tightening_save_goes_straight_through(self):
        view = self.call("/api/profile")[1]
        config = self.config_with("guard", "forbidden", [*view["off_limits"]["forbidden"], "Nimbus"])
        status, data = self.call("/api/profile", {"changes": {"config": config}, "based_on": view["versions"]})
        self.assertEqual(status, 200)
        self.assertIn("Nimbus", data["off_limits"]["forbidden"])
        self.assertEqual(self.sent, [])

    def test_the_facts_tab_asks_for_a_code_too(self):
        facts = self.call("/api/facts")[1]
        terms = next(f for f in facts["files"] if f["key"] == "terms")
        body = {"file": "terms", "version": terms["version"], "text": terms["text"] + "Kubernetes\n"}
        status, data = self.call("/api/facts", body)
        self.assertEqual(status, 428)
        status, _ = self.call("/api/facts", {**body, "request_id": data["request_id"], "code": self.code()})
        self.assertEqual(status, 200)
        self.assertIn("Kubernetes", profile.read("terms"))

    def test_a_commented_term_saves_on_the_facts_tab_without_a_code(self):
        terms = next(f for f in self.call("/api/facts")[1]["files"] if f["key"] == "terms")
        status, _ = self.call("/api/facts", {"file": "terms", "version": terms["version"], "text": terms["text"] + "# Zigbee\n"})
        self.assertEqual((status, self.sent), (200, []))
        self.assertIn("# Zigbee", profile.read("terms"))
        # The Skills section reads it as a comment too, never as a term to show or take off.
        shown = [entry["term"] for group in self.call("/api/profile")[1]["term_groups"] for entry in group["terms"]]
        self.assertNotIn("Zigbee", shown)

    def test_a_save_that_would_be_refused_never_costs_a_code(self):
        view = self.call("/api/profile")[1]
        loosens = profile.read("terms") + "Kubernetes\n"
        for changes in ({"terms": loosens, "facts": "  \n"}, {"terms": loosens + "bell\x07\n"},
                        {"terms": loosens, "config": "[candidate\n"}, {"terms": loosens, "resume": 5}):
            with self.subTest(list(changes)):
                self.assertEqual(self.call("/api/profile", {"changes": changes, "based_on": view["versions"]})[0], 400)
        terms = next(f for f in self.call("/api/facts")[1]["files"] if f["key"] == "terms")
        for text in (terms["text"] + "Kubernetes\x00\n", "Kubernetes " * 20_000, None):
            with self.subTest(repr(text)[:20]):
                self.assertEqual(self.call("/api/facts", {"file": "terms", "version": terms["version"], "text": text})[0], 400)
        self.assertEqual(self.sent, [])
        self.assertIsNone(confirm._pending)

    def test_putting_back_a_whole_save_restores_every_file_it_changed(self):
        view = self.call("/api/profile")[1]
        terms, facts = profile.read("terms"), profile.read("facts")
        without = re.sub(r"(?m)^FreeRTOS\r?\n", "", terms)
        changes = {"terms": without, "facts": facts.replace("Hired 4 engineers", "Hired 5 engineers")}
        self.assertNotEqual(changes["facts"], facts)
        view = self.call("/api/profile", {"changes": changes, "based_on": view["versions"]})[1]
        stamp = view["history"][0]["stamp"]
        body = {"stamp": stamp, "whole": True, "based_on": view["versions"]}
        status, data = self.call("/api/profile/put-back", body)
        self.assertEqual((status, data["changes"]), (428, ["approve “FreeRTOS” for every draft"]))
        status, data = self.call("/api/profile/put-back", {**body, "request_id": data["request_id"], "code": self.code()})
        self.assertEqual(status, 200)
        self.assertEqual((profile.read("terms"), profile.read("facts")), (terms, facts))
        latest = [e for e in data["history"] if e["stamp"] == data["history"][0]["stamp"]]
        self.assertEqual({e["key"] for e in latest}, {"terms", "facts"})
        self.assertRegex(latest[0]["reason"], r"^Put back (approved-terms.txt and facts.md|facts.md and approved-terms.txt) as they were")
        # A save whose copies have gone can't be put back whole, and says so rather than putting back part of it.
        (self.root / "data" / "history" / "facts" / f"{stamp}.md").unlink()
        status, data = self.call("/api/profile/put-back", {**body, "based_on": profile.versions()})
        self.assertEqual(status, 400)
        self.assertIn("no longer kept", data["error"])

    def test_allowed_hosts_and_unknown_files_are_refused(self):
        view = self.call("/api/profile")[1]
        config = self.config_with("dashboard", "allowed_hosts", ["tower"])
        status, data = self.call("/api/profile", {"changes": {"config": config}, "based_on": view["versions"]})
        self.assertEqual(status, 400)
        self.assertIn("only be changed in the file", data["error"])
        status, _ = self.call("/api/profile", {"changes": {"../secrets": "x"}, "based_on": view["versions"]})
        self.assertEqual(status, 400)
        self.assertEqual(self.sent, [])

    def test_a_stale_form_is_refused_before_any_code_is_sent(self):
        view = self.call("/api/profile")[1]
        (self.root / "profile" / "approved-terms.txt").write_bytes(b"Changed elsewhere\n")
        body = {"changes": {"terms": "Changed elsewhere\nKubernetes\n"}, "based_on": view["versions"]}
        self.assertEqual(self.call("/api/profile", body)[0], 409)
        facts = self.call("/api/facts")[1]
        terms = next(f for f in facts["files"] if f["key"] == "terms")
        stale = {"file": "terms", "version": "old", "text": terms["text"] + "Rust\n"}
        self.assertEqual(self.call("/api/facts", stale)[0], 409)
        self.assertEqual(self.sent, [])

    def test_putting_back_an_earlier_copy_that_loosens_a_check_needs_a_code(self):
        view = self.call("/api/profile")[1]
        without = re.sub(r"(?m)^FreeRTOS\r?\n", "", profile.read("terms"))
        status, view = self.call("/api/profile", {"changes": {"terms": without}, "based_on": view["versions"], "step": "skills"})
        self.assertEqual((status, self.sent), (200, []))  # Removing a term tightens, so it needs no code.
        stamp = view["history"][0]["stamp"]
        status, kept = self.call(f"/api/profile/kept?key=terms&stamp={stamp}")
        self.assertEqual(status, 200)
        self.assertIn("+FreeRTOS", kept["diff"])
        body = {"key": "terms", "stamp": stamp, "based_on": view["versions"]}
        status, data = self.call("/api/profile/put-back", body)
        self.assertEqual((status, data["changes"]), (428, ["approve “FreeRTOS” for every draft"]))
        status, data = self.call("/api/profile/put-back", {**body, "request_id": data["request_id"], "code": self.code()})
        self.assertEqual(status, 200)
        self.assertIn("FreeRTOS", data["terms"])
        self.assertTrue(data["history"][0]["reason"].startswith("Put back approved-terms.txt"))
        self.assertEqual(profile.kept("terms", data["history"][0]["stamp"]), without)

    def test_put_back_refuses_a_stale_form_and_a_copy_that_isnt_kept(self):
        view = self.call("/api/profile")[1]
        view = self.call("/api/profile", {"changes": {"terms": "CAN\n"}, "based_on": view["versions"]})[1]
        stamp = view["history"][0]["stamp"]
        (self.root / "profile" / "approved-terms.txt").write_bytes(b"Changed elsewhere\n")
        self.assertEqual(self.call("/api/profile/put-back", {"key": "terms", "stamp": stamp, "based_on": view["versions"]})[0], 409)
        for query in ("key=terms&stamp=../x", "key=../x&stamp=" + stamp, "key=terms&stamp=20200101T000000000000Z"):
            self.assertEqual(self.call(f"/api/profile/kept?{query}")[0], 404, query)
        self.assertEqual(self.call("/api/profile/put-back", {"key": "../x", "stamp": stamp, "based_on": {}})[0], 400)
        self.assertEqual(self.sent, [])

    def test_a_waiting_code_can_be_sent_again_or_cancelled(self):
        view = self.call("/api/profile")[1]
        body = {"changes": {"terms": profile.read("terms") + "Rust\n"}, "based_on": view["versions"]}
        first = self.call("/api/profile", body)[1]
        status, second = self.call("/api/profile/code", {"action": "resend", "request_id": first["request_id"]})
        self.assertEqual((status, len(self.sent)), (200, 2))
        self.assertEqual(self.call("/api/profile/code", {"action": "cancel", "request_id": second["request_id"]})[0], 200)
        status, data = self.call("/api/profile", {**body, "request_id": second["request_id"], "code": self.code()})
        self.assertEqual((status, data.get("code_failed")), (403, True))


if __name__ == "__main__":
    unittest.main()
