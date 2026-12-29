"""The words Pyrite uses for itself: one name for the board check everywhere it's shown (#557), and a page of the guide
that says what each word means, in the names the code uses (#572)."""
import ast
import re
import unittest
from pathlib import Path

import support

import test_announce
from pyrite import daily, guide, health, profile, store, words

PACKAGE = store.CODE_ROOT / "tools" / "pyrite"
PAN = re.compile(r"\bpan(s|ned|ning)?\b", re.I)
# The pan's id in the code and in stored data, which is an icon's too, and what the computer's own scheduler lists it
# as, which a task already set up keeps.
NAMES = {"pan", "Pyrite pan", "pyrite-pan"}


def said_in_python(path: Path) -> list[str]:
    """Every string in a module but its docstrings and the names above, with the parts an f-string says between its values."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body and isinstance(node.body[0], ast.Expr)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and node.value not in NAMES]


def said_on_the_page(path: Path) -> list[str]:
    """Each line of a script or page with its comments, the icon's file and the pan's id taken out."""
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    lines = [re.sub(r"(^|\s)//.*", "", line) for line in text.splitlines()]
    return [re.sub(r'"pan"|pan-\d+', "", line) for line in lines]


class OneNameTests(unittest.TestCase):
    maxDiff = None

    def test_nothing_shown_calls_the_board_check_a_pan(self):
        found = []
        for path in sorted(PACKAGE.glob("**/*.py")):
            found += [f"{path.name}: {text.strip()[:120]}" for text in said_in_python(path) if PAN.search(text)]
        for path in sorted([*PACKAGE.glob("static/**/*.js"), *PACKAGE.glob("static/*.html")]):
            found += [f"{path.name}: {line.strip()[:120]}" for line in said_on_the_page(path) if PAN.search(line)]
        self.assertEqual("\n".join(found), "", "Say board check, as the button does.")

    def test_the_guide_says_it_too_but_for_the_table_that_ties_the_two(self):
        # The icon is a gold pan, and the computer's scheduler lists the task as Pyrite pan.
        found = []
        for path in sorted(store.CODE_ROOT.glob("docs/*.md")):
            for line in path.read_text(encoding="utf-8").splitlines():
                told = re.sub(r"`[^`]*`|\*\*Pyrite pan\*\*|[Gg]old pan|Panned from the boards", "", line)
                if PAN.search(told) and not line.startswith("| Check boards now | Pan |"):
                    found.append(f"{path.name}: {line[:120]}")
        self.assertEqual("\n".join(found), "", "Say board check, as the button does.")


class RoleTypeTests(unittest.TestCase):
    """What you name under Roles you want is a role type everywhere it's shown (#774). `track` is its id: in search.toml, in
    addresses and saved filters, and in the run notes' own heading."""
    maxDiff = None
    # The files' own names for it, and what git and a posting do.
    FILES = re.compile(r"\[\[track\]\]|Emphasis by track|git tracks|a track change|Pyrite tracks")
    TRACK = re.compile(r"\b(?:tracks?|kinds? of role)\b", re.I)

    def test_the_page_says_it(self):
        found = []
        for path in sorted([*PACKAGE.glob("static/**/*.js"), *PACKAGE.glob("static/*.html")]):
            for line in said_on_the_page(path):
                for quoted in re.findall(r'"([^"]*)"|`([^`]*)`', line):
                    # Not the code in a template's ${}, nor an id: one with a dash, or a word by itself in lower case.
                    said = re.sub(r"\$\{[^}]*\}?|\b\w+-[\w-]+", "", self.FILES.sub("", "".join(quoted)))
                    # Roles so far is a note in your own words on the kinds of role you've gone for.
                    if self.TRACK.search(said) and said != "track" and "Roles so far" not in line:
                        found.append(f"{path.name}: {line.strip()[:160]}")
        self.assertEqual("\n".join(found), "", "Say role type, as Roles you want does.")

    def test_the_guide_says_it(self):
        found = []
        for path in sorted(store.CODE_ROOT.glob("docs/*.md")):
            for line in path.read_text(encoding="utf-8").splitlines():
                told = re.sub(r"`[^`]*`", "", self.FILES.sub("", line))
                if re.search(r"\btracks?\b", told, re.I):
                    found.append(f"{path.name}: {line[:160]}")
        self.assertEqual("\n".join(found), "", "Say role type, as Roles you want does.")

    def test_what_the_server_says_says_it(self):
        found = []
        for path in sorted(PACKAGE.glob("**/*.py")):
            found += [f"{path.name}: {text.strip()[:160]}" for text in said_in_python(path)
                      if re.search(r"\b(?:a|any|each|every|no|same|this|your) tracks?\b", self.FILES.sub("", text))]
        for path in sorted(PACKAGE.glob("*.md")):  # What a run is asked to do.
            found += [f"{path.name}: {line[:160]}" for line in path.read_text(encoding="utf-8").splitlines()
                      if re.search(r"\btracks?\b", self.FILES.sub("", line), re.I)]
        found += [f"Profile, {step['label']}: {step['why']}" for step in profile.STEPS
                  if step["id"] in ("coverage", "roles") and self.TRACK.search(step["why"])]
        self.assertEqual("\n".join(found), "", "Say role type, as Roles you want does.")

    def test_a_job_at_a_terminal_says_it(self):
        said = words.job({"id": 1, "title": "Data Engineer", "company": "Contoso", "status": "new", "score": 70, "track": "Data platform"})
        self.assertIn("role type Data platform", said)
        self.assertIn("role types under Emphasis by track", words.generic({"leanings": [], "made": []}))


def shown() -> str:
    """Everything the package says, in one lower-case text."""
    said = [text for path in PACKAGE.glob("**/*.py") for text in said_in_python(path)]
    said += [line for path in [*PACKAGE.glob("static/**/*.js"), *PACKAGE.glob("static/*.html")] for line in said_on_the_page(path)]
    return "\n".join(said).lower()


class WordsPageTests(unittest.TestCase):
    """docs/words.md can't drift from the code: what the code names is on it, and what's on it is still said."""

    def setUp(self):
        self.terms = guide.terms()

    def test_every_name_the_code_has_for_a_job_or_a_run_is_there(self):
        named = {words.status_name(status) for status in store.ACTIVE}
        # The board names each stage, and Closed says a posting that came down apart from the rest.
        page = (PACKAGE / "static" / "app.js").read_text(encoding="utf-8")
        named |= {label for _key, label in re.findall(r'(\w+): "([^"]+)"', re.search(r"const CLOSED_LABELS = \{(.*?)\}", page)[1])}
        named |= {"Skip" if fit == "skip" else f"{fit.capitalize()} fit" for fit in daily.FITS}
        named |= set(health.RUN_LABELS.values())
        self.assertEqual(sorted(named - set(self.terms)), [], "Say what it means in docs/words.md.")

    def test_every_word_on_it_is_one_the_dashboard_says(self):
        said = shown() + " " + " ".join(f"{fit} fit" for fit in daily.FITS)
        self.assertEqual([term for term in self.terms if term.lower() not in said], [])

    def test_each_word_is_said_in_one_plain_sentence(self):
        for term, means in self.terms.items():
            with self.subTest(term):
                self.assertLessEqual(len(means.split()), 26)
                self.assertNotRegex(means, r"[.!?;]|\u2014")
                self.assertTrue(means[0].isupper())
        text = guide.page("words")["text"]
        self.assertEqual(text.count("| **"), len(self.terms), "A word is there twice, or its row couldn't be read.")

    def test_the_index_and_help_list_it_first(self):
        self.assertEqual([page["name"] for page in guide.pages()][:2], ["README", "words"])

    def test_a_copy_with_no_docs_folder_has_no_words(self):
        with support.mock.patch.object(guide, "DOCS", store.CODE_ROOT / "nowhere"):
            guide.terms.cache_clear()
            self.assertEqual((guide.terms(), guide.means()), ({}, {}))
        guide.terms.cache_clear()


class OnThePage(test_announce.InTheBrowser):
    """The fit marks and the verdict's "assay" say what they mean, by mouse and by keyboard (#572)."""

    SAID = """() => { const hint = document.querySelector("#hint"); return hint && !hint.hidden ? hint.innerText : ""; }"""

    def setUp(self):
        super().setUp()
        self.job = self.add(status="shortlisted", company="Alder Motion", title="Firmware Engineer", fit="stretch", fit_reason="No people management.",
                            check_result='{"ok": false, "errors": ["Resume uses numbers no source backs: 14."], "warnings": []}')
        self.conn.commit()

    def test_a_fit_says_what_it_means_with_its_reason(self):
        def look(page):
            card = page.locator("#board button.card", has_text="Alder Motion")
            stops = page.evaluate("() => document.querySelectorAll('#board .card [tabindex], #board .card a').length")
            card.locator(".pill", has_text="Stretch fit").hover()
            page.wait_for_function("() => !document.querySelector('#hint').hidden")
            hovered = page.evaluate(self.SAID)
            page.mouse.move(5, 5)
            page.wait_for_function("() => document.querySelector('#hint').hidden")
            page.keyboard.press("Tab")
            card.focus()
            page.wait_for_function("() => !document.querySelector('#hint').hidden")
            focused = page.evaluate(self.SAID)
            page.keyboard.press("Escape")
            gone = page.evaluate(self.SAID)
            return stops, hovered, focused, gone, page.evaluate("() => document.activeElement.classList.contains('card')")
        stops, hovered, focused, gone, on_card = self.browse(look, "#pipeline")
        self.assertEqual(stops, 0)  # No Tab stop of its own on every card.
        self.assertIn(guide.terms()["Stretch fit"], hovered)
        self.assertIn("No people management.", hovered)
        self.assertEqual(focused, hovered)
        self.assertEqual((gone, on_card), ("", True))

    def test_the_verdicts_assay_is_a_way_to_the_page_of_words(self):
        def look(page):
            self.open_panel(page, "Documents")
            link = page.locator("#drawer .verdict a.term")
            link.wait_for()
            heading = page.locator("#drawer .verdict [role=heading]").inner_text()
            page.keyboard.press("Tab")
            link.focus()
            page.wait_for_function("() => !document.querySelector('#hint').hidden")
            said = page.evaluate(self.SAID)
            described = link.get_attribute("aria-description")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.querySelector('#help-page h1') && location.hash.startsWith('#help/words')")
            page.wait_for_function("() => document.activeElement.dataset.heading")
            return heading, said, described, page.evaluate("() => [document.activeElement.innerText, document.querySelector('#drawer').hidden, document.querySelector('#hint').hidden]")
        heading, said, described, after = self.browse(look, f"#job-{self.job}")
        self.assertEqual(heading, "The assay blocked this draft")
        self.assertIn(guide.terms()["Assay"], said)
        self.assertEqual(described, guide.terms()["Assay"] + ".")
        self.assertEqual(after, ["Drafts and the assay", True, True])

    def test_its_line_has_the_keyboard_every_time_not_only_the_first(self):
        # With the page of words drawn already, focus went to its title, off the screen above the line (#704).
        self.conn.execute("UPDATE jobs SET status = 'needs_fix'")
        self.conn.commit()

        def look(page):
            page.wait_for_function("() => state !== null")
            found = []
            for back in ("#sluice", "#sluice", "#pipeline", "#pipeline", "#help/words", "#settings"):
                page.evaluate("(to) => { location.hash = to; }", back)
                page.wait_for_function("() => document.querySelector('#drawer').hidden")
                if back == "#pipeline":
                    page.locator("#board button.card", has_text="Alder Motion").click()
                elif back == "#sluice":
                    page.locator("#orders button", has_text="Alder Motion").first.click()
                else:
                    page.evaluate("(id) => { location.hash = `#job-${id}`; }", self.job)
                self.open_panel(page, "Documents")
                link = page.locator("#drawer .verdict a.term")
                link.wait_for()
                page.keyboard.press("Tab")
                link.focus()
                page.keyboard.press("Enter")
                page.wait_for_function("() => document.querySelector('#drawer').hidden && document.querySelector('#help-page h1')")
                page.wait_for_timeout(150)  # Focus that's been lost is put back a moment after.
                found.append(page.evaluate("""() => { const at = document.activeElement, box = at.getBoundingClientRect();
                  return [at.innerText, box.top >= 0 && box.bottom <= innerHeight]; }"""))
            return found
        self.assertEqual(self.browse(look, "#sluice"), [["Drafts and the assay", True]] * 6)

    def test_on_a_phone_no_word_in_a_table_is_cut_in_two(self):
        cut = """() => { const found = [];
          for (const cell of document.querySelectorAll("#help-page th, #help-page td")) {
            const walk = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
            while (walk.nextNode()) for (const m of walk.currentNode.data.matchAll(/[A-Za-z']+/g)) {
              if (walk.currentNode.parentElement.closest("code")) continue;
              const range = document.createRange();
              range.setStart(walk.currentNode, m.index); range.setEnd(walk.currentNode, m.index + m[0].length);
              if (range.getClientRects().length > 1) found.push(m[0]);
            }
          }
          return [found, document.documentElement.scrollWidth - innerWidth]; }"""

        def look(page):
            found = {}
            for name in ("words", "README", "dashboard"):
                page.goto(f"{page.url.split('#')[0]}#help/{name}")
                page.wait_for_function("(name) => helpOnShow && helpOnShow.name === name", arg=name)
                found[name] = page.evaluate(cut)
            return found
        found = self.browse(look, "", width=390, height=844)
        self.assertEqual(found, {name: [[], 0] for name in ("words", "README", "dashboard")})


if __name__ == "__main__":
    unittest.main()
