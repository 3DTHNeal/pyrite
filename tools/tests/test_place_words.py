"""The words that say where a job is, and those a letter denies: neither claims a skill, so neither costs another Claude
call, and what only the posting names still blocks an answer (#871, #872)."""
import re
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import support
from support import CFG, LETTER, RESUME, SOURCES, assert_linear

import test_title_corpus as corpus
from pyrite import answers, checks

DULUTH = "Duluth, MN"
POSTING = ("Larkspur Devices builds the Tern flight controller in Duluth, MN, and in Fargo, North Dakota, with Renesas encoders and "
           "Kubernetes. Pay is $150,000 to $180,000.")
NAMED = "names terms not in your approved sources"


def answer(text, location=DULUTH, posting=POSTING, **kw):
    return checks.check_text(text, "answer", CFG, SOURCES, "Larkspur Devices", "Staff Firmware Engineer", posting=posting,
                             location=location, **kw)


def letter(text, location=DULUTH, posting=POSTING):
    draft = LETTER.replace(corpus.CLOSING, f"{text} {corpus.CLOSING}")
    assert draft != LETTER
    return checks.check_drafts({"cover-letter.md": draft}, CFG, SOURCES, corpus.RIVERA.record, *corpus.RIVERA.letter_role,
                               posting, location=location)["cover-letter.md"]


class ATieToTheTown(unittest.TestCase):
    """#948: a clause that claims a tie to the job's town is worth a look unless your sources say it. One that only says you live
    near it or would move there isn't."""
    DAYTON = "Dayton, OH"
    TIE = "claims a tie to"
    CLAIMED = (
        "I grew up near Dayton and want to move back.", "I have friends in Dayton, and I would move for this role.",
        "I was born in Dayton.", "I was born and raised in Dayton, Ohio.", "I have family in Ohio.", "I have close family living near Dayton.",
        "My wife's family lives in Dayton.", "My parents live an hour from Dayton.", "I lived in Dayton for six years.",
        "I used to live near Dayton.", "I own a house in Dayton.", "We have a home near Dayton.", "I spent my childhood in Dayton.",
        "I would move to Dayton, where I grew up.", "I would move to Dayton, where my sister lives.", "I'm from Dayton.",
        "I would love to move to Dayton, since I have family there.", "I would move to Dayton. I have family there.",
        "I'd relocate to Dayton to be closer to family in the area.", "Dayton is my hometown.", "I grew up on a farm outside Dayton.",
        "I do not live in Dayton, but I have family there.", "I grew up\nnear Dayton.", "I was brought up in Dayton.",
        "I was born and brought up in Dayton.", "Brought up in Dayton, I know the area.", "My wife was brought up near Dayton.", "I built a house in Dayton.",
        "I built my home in Dayton.", "My partner lives in Dayton.", "Our kids were born in Dayton.",
    )
    PLAIN = (
        "I would move to Dayton.", "I live near Dayton.", "I live an hour from Dayton.", "I'm 40 minutes from Dayton.", "I am near Dayton.",
        "My family and I would move to Dayton.", "My wife and I live near Dayton.", "My family would be happy to live in Dayton.",
        "I have no family in Dayton.", "I have never lived in Dayton.", "My home is 40 minutes from Dayton.",
        "I would like to raise a family in Dayton.", "I am moving to Dayton in June with my family.", "I would find a home in Dayton.",
        "Dayton is where I would like to live.", "I have a home office near Dayton.", "I have lived in the United States since 2015.",
    )
    # Work, and names that share a word with a tie. Any of these may name Dayton as a term, and none as a tie.
    WORK = ("Our sister plant in Dayton built the drives.", "I have a family of drives running in Dayton.", "I raised yield at the plant in Dayton.",
            "I grew up fixing tractors, and I ran a plant in Dayton.", "We brought up our first board in Dayton.",
            "I brought up the motor board at the lab in Dayton.", "I designed and brought up the drives in Dayton.", "Brought up the motor board in Dayton.",
            "The board was brought up in Dayton.", "The product was born in Dayton.", "I built a home automation controller in Dayton.",
            "I built home energy meters in Dayton.", "I've lived the problem you describe in Dayton.", "I worked with our partner in Dayton.", "I would be glad to work with your partner teams in Dayton.")

    def ties(self, text, check=letter, sources=SOURCES, location=DAYTON):
        # With the town in the sources, as one you've worked in is, no other warning names it.
        with_town = f"{sources}\n- Commissioned drives at a customer's plant in Dayton, Ohio"
        with mock.patch.object(sys.modules[__name__], "SOURCES", with_town):
            errors, warnings = check(text, location)
        self.assertEqual([error for error in errors if self.TIE in error], [])
        return [warning for warning in warnings if self.TIE in warning]

    def test_a_tie_no_source_gives_is_worth_a_look_and_quoted(self):
        for text in self.CLAIMED:
            for check in (letter, answer):
                with self.subTest(text, check=check.__name__):
                    [said] = self.ties(text, check)
                    self.assertIn(" ".join(re.split(r"(?<=\.) ", text)[-1].split())[:40], said)

    def test_with_the_town_in_no_source_it_warns_once_and_never_blocks(self):
        for text in ("I grew up near Dayton and want to move back.", "I have friends in Dayton, and I would move for this role.",
                     "My sister has a farm in Dayton, so I would relocate for this role."):
            with self.subTest(text):
                errors, warnings = letter(text, self.DAYTON)
                self.assertEqual((errors, len([said for said in warnings if "Dayton" in said])), ([], 1), warnings)

    def test_living_near_it_or_moving_there_isnt_a_tie(self):
        for text in self.PLAIN + self.WORK:
            for check in (letter, answer):
                with self.subTest(text, check=check.__name__):
                    self.assertEqual(self.ties(text, check), [])
        for text, location in WhereTheJobIs.LIVING:
            if text not in WhereTheJobIs.TIES:
                with self.subTest(text):
                    self.assertEqual(self.ties(text, location=location), [])

    def test_your_sources_can_say_it_and_only_that(self):
        for fact, text, backed in (
                ("Grew up in Dayton, Ohio", "I grew up near Dayton and want to move back.", True),
                ("Grew up in Dayton, Ohio", "I grew up in Ohio.", True),
                ("Family near Dayton, OH", "My sister lives in Dayton.", True),
                ("Family near Dayton, OH", "I have friends in Dayton.", False),
                ("Grew up in Ohio", "I grew up in Dayton.", False),
                ("Firmware Engineer, Dayton, OH, Aug 2012 to Jun 2017", "I lived in Dayton for five years.", True),
                ("Firmware Engineer, Dayton, OH, Aug 2012 to Jun 2017", "I grew up in Dayton.", False)):
            with self.subTest(fact, text=text):
                self.assertEqual(not self.ties(text, sources=f"{SOURCES}\n- {fact}"), backed)

    def test_a_sentence_you_confirmed_word_for_word_is_yours_to_say(self):
        said = "I have friends in Dayton and would like to live closer to them."
        TITLE = corpus.RIVERA.letter_role[1]
        for facts, text, warned in (
                (f"- {said}", said, []),
                (f"- {said}", f"I would move to Dayton for this role. {said} Could we talk?", []),
                (f"- {said} <!-- where: cover letter -->", said, []),
                (f"- {said} <!-- where: an answer -->", said, [said]),
                (f"- {said} <!-- where: resume, Experience -->", said, [said]),
                (f"- {said}", "I have friends in Dayton.", ["I have friends in Dayton."]),
                (f"- {said}", "I grew up in Dayton.", ["I grew up in Dayton."]),
                (f"- {said}", f"{said} I grew up there.", ["I grew up there."]),
                (f"- {said} I grew up in Dayton.", "I grew up in Dayton.", ["I grew up in Dayton."]),
                (f"- {said}", f"- {said}", []),
                # Held to what prints, not to the body, which has lost the job's title and the length of a meeting.
                (f"- {said}", said.replace("friends", f"{TITLE} friends"), ["friends in Dayton"]),
                (f"- {said}", f"{said} {said.replace('friends', f'{TITLE} friends')}", ["friends in Dayton"]),
                (f"- {said}", said.replace("friends", "friends*"), ["friends"]),
                ("- I lived in Dayton for 10 years.", "I lived in Dayton for 1⁰ years.", ["I lived in Dayton"]),
                (f"- I have friends in Dayton and want the {TITLE} role.", f"I have friends in Dayton and want the {TITLE} role.", []),
                ("- I have friends in Dayton and would welcome a 30-minute call.", "I have friends in Dayton and would welcome a 30-minute call.", []),
                # "There" may be any town.
                ("- I have friends there.", "I would move to Dayton. I have friends there.", ["I have friends there."])):
            with self.subTest(facts, text=text):
                confirmed = checks.confirmed_lines(CFG, f"## Confirmed lines\n{facts}\n")
                draft = LETTER.replace(corpus.CLOSING, f"{text} {corpus.CLOSING}")
                # With the town in the sources, as in ties() above, so no other warning names it first.
                with_town = f"{SOURCES}\n- Commissioned drives at a customer's plant in Dayton, Ohio"
                warnings = checks.check_text(draft, "letter", CFG, with_town, *corpus.RIVERA.letter_role, posting=POSTING,
                                             location=self.DAYTON, confirmed=confirmed)[1]
                found = [warning for warning in warnings if self.TIE in warning]
                self.assertEqual(len(found), len(warned), found)
                for one, warning in zip(warned, found, strict=True):
                    self.assertIn(one, warning)

    def test_a_confirmed_tie_approves_no_other_claim_of_the_place(self):
        confirmed = checks.confirmed_lines(CFG, "## Confirmed lines\n- I have friends in Dayton.\n")
        draft = LETTER.replace(corpus.CLOSING, f"I have friends in Dayton. I ran a plant in Dayton. {corpus.CLOSING}")
        warnings = checks.check_text(draft, "letter", CFG, SOURCES, *corpus.RIVERA.letter_role, posting=POSTING,
                                     location=self.DAYTON, confirmed=confirmed)[1]
        self.assertTrue([warning for warning in warnings if NAMED in warning and "Dayton" in warning], warnings)

    def test_a_job_or_an_address_over_two_lines_says_where_you_lived(self):
        # #951: the town on one line, and the dates, the state, the phone or the email on the next.
        fargo, dakota = "I lived in Fargo for four years.", "I lived in North Dakota for four years."
        for source in (
                "## Experience\n### Prairie Avionics | Fargo, ND\n**2014 – 2018**\n- Built the test bench.",
                "### Prairie Avionics | Fargo, ND\n\n*Jun 2014 – May 2018*\n\n- Built the test bench.",
                "### Prairie Avionics, Fargo, ND\n#### Firmware Engineer | 2014 – 2018\n- Built the test bench.",
                "### Prairie Avionics – Fargo, North Dakota\n**Firmware Engineer**\n2014 – 2018\n- Built the test bench.",
                "### Prairie Avionics | 2014 – 2018\n#### Firmware Engineer | Fargo, ND\n- Built the test bench.",
                "### Prairie Avionics | 2014 – 2018\n**Firmware Engineer**, Fargo, ND\n- Built the test bench.",
                "### Firmware Engineer (Fargo, ND)\nPrairie Avionics, 2014 – 2018",
                "### Prairie Avionics | 2012 – 2018\n#### Lead | Dayton, OH | 2016 – 2018\n- Ran it.\n#### Engineer | Fargo, ND\n- Built it.",
                "# Jordan Ellis\n= Firmware Engineer\nFargo, ND 58102\njordan@example.com\n\n## Summary\nFirmware engineer.",
                "# Jordan Ellis\n12 Oak St\nFargo, ND 58102\n701 555 0142\n## Summary",
                "# Jordan Ellis\n\n12 Oak St, Fargo\nND 58102\n\njordan@example.com\n\n## Summary",
                "# Jordan Ellis\n@ jordan@example.com · 701 555 0142\nAddress: Fargo, ND\n## Summary",
                "# Jordan Ellis\nFargo, ND · linkedin.com/in/jordan-ellis\njordan@example.com",
                "# Fact bank\nWhat is true.\n\n## Contact\n- **Location:** Fargo, ND\n- **Email:** jordan@example.com\n\n## Timeline"):
            for text in (fargo, dakota):
                with self.subTest(source, text=text):
                    self.assertEqual(checks.tie_warnings(text, source, "Fargo, ND", "Letter", []), [])
            # And it's no tie of any other kind, or to any other town.
            self.assertTrue(checks.tie_warnings("I grew up in Fargo.", source, "Fargo, ND", "Letter", []), source)
            self.assertTrue(checks.tie_warnings("I lived in Moorhead for four years.", source, "Moorhead, MN", "Letter", []), source)
        madison = "# Jordan Ellis\nMadison\nWI 53703\njordan@example.com\n\n## Summary"
        for text in ("I have lived in Madison for ten years.", "I have lived in Wisconsin for ten years."):
            self.assertEqual(checks.tie_warnings(text, madison, "Madison, WI", "Letter", []), [])
            self.assertEqual(self.ties(text, sources=f"{SOURCES}\n{madison}", location="Madison, WI"), [])

    def test_lines_that_arent_one_job_or_one_address_say_nothing_together(self):
        for source in (
                # Another job's dates, a project named after a town, and a job's own bullets.
                "### Fargo display rig\n- Built it.\n### Prairie Avionics | Dayton, OH\n**2014 – 2018**\n- Built the test bench.",
                "### Fargo display rig\n### Prairie Avionics\n**2014 – 2018**", "### Fargo display rig\n**2014 – 2018**\n- Built it.",
                "### Prairie Avionics | Fargo, ND\n- Built the 2014 test bench.", "### Prairie Avionics | Fargo, ND\n\n## Education\nB.S., 2012",
                "### Prairie Avionics | 2014 – 2018\n- Built a rig in Dayton\n- Shipped it to a plant in Fargo, ND\n- Kept it up.",
                "### Prairie Avionics | 2014 – 2018\n#### Engineer | Dayton, OH\nShipped the rig and the drives that go with it to plants in Austin, Fargo, ND",
                "### Prairie Avionics | 2014 – 2018\n#### Engineer | Dayton, OH | 2014 – 2016\n- Ran it.\n### Teton Drives\n#### Lead | Fargo, ND\n- Built it.",
                "### Prairie Avionics\n#### Engineer | Dayton, OH | 2014 – 2016\n- Ran it.\n#### Lead | Fargo, ND\n- Built it.",
                "## Projects | 2014\nFargo, ND",
                # The employer's address in a master letter, what stands in a summary, and a place you'd move to.
                "# Jordan Ellis\n@ jordan@example.com · 701 555 0142\n\nDecember 1, 2026\n\nTeton Drives\nFargo, ND 58102\n\nDear Hiring Manager,",
                "# Jordan Ellis\njordan@example.com\n\nTeton Drives\nFargo, ND 58102\n701 555 0177\n\nDear Hiring Manager,\n## Contact\nDayton, OH",
                "# Jordan Ellis\njordan@example.com\nWorked with plants in Austin, Fargo, and Dayton.\n## Summary",
                "# Jordan Ellis\njordan@example.com\nWilling to move to: Fargo, ND\n## Summary", "# Jordan Ellis\njordan@example.com\n## Summary\nFargo, ND",
                "# Jordan Ellis\nFargo, ND\n\n## Summary\nFirmware engineer.\n\n## Contact\njordan@example.com",
                # A town of that name in another state.
                "### Prairie Avionics | Fargo, GA\n**2014 – 2018**", "# Jordan Ellis\nFargo\nGA 31631\njordan@example.com\n## Summary"):
            for text in ("I lived in Fargo for four years.", "I lived in North Dakota for four years."):
                with self.subTest(source, text=text):
                    self.assertEqual(len(checks.tie_warnings(text, source, "Fargo, ND", "Letter", [])), 1)

    def test_only_a_life_an_address_or_a_job_there_says_you_lived_there(self):
        job = "### Teton Drives | Dayton, OH | 2014 – 2018\n"
        for source in (
                # What a job's lines say of its work, and a client's place under it.
                *(f"{job}{line}" for line in (
                    "Sold to plants in Fargo", "Built drives in Fargo, ND", "Client site in Fargo, ND", "Never worked in Fargo", "Client site, Fargo, ND",
                    "**Client: Holt Foods, Fargo, ND**", "*Sold to plants in Austin, Fargo, ND*", "**Fargo, ND**")),
                "- Commissioned drives at a customer's plant in Fargo, ND, in 2016", "- Shipped the 2014 rig to Fargo, ND", "- Raised yield 4% in Fargo in 2016",
                "- Customer plant, Fargo, ND, 2016", "Sold to plants in Austin, Fargo, ND 2016", "- Opened the 2017 trade show in Fargo",
                # A remote job.
                "### Prairie Avionics | Fargo, ND (Remote)\n**2014 – 2018**", "### Prairie Avionics | 2014 – 2018\n#### Engineer | Remote (HQ in Fargo, ND)",
                "### Prairie Avionics | Fargo, ND | 2014 – 2018\n#### Engineer | Remote", "### Prairie Avionics | Fargo, ND | Remote | 2014 – 2018",
                "- Engineer (remote), Prairie Avionics, Fargo, ND, 2014 – 2018",
                # A role of the same employer's in another town.
                "### Prairie Avionics | Fargo, ND\n#### Lead | Dayton, OH | 2014 – 2018",
                # The employer's address in a letter, and others who live there.
                "# J E\n@ jordan@example.com\n\n500 Main St\nFargo, ND 58102\n\nDear Hiring Manager,", "# J E\njordan@example.com\n\nFargo, ND\n\nDear Hiring Manager,",
                "- Never lived in Fargo", "- Worked with a supplier based in Fargo, ND", "- My sister lives in Fargo", "- Built home energy meters in Fargo"):
            for text in ("I lived in Fargo for four years.", "I have lived in North Dakota."):
                with self.subTest(source, text=text):
                    self.assertEqual(len(checks.tie_warnings(text, source, "Fargo, ND", "Letter", [])), 1)

    def test_a_life_an_address_or_a_job_there_does_however_its_put(self):
        for source in (
                "- Lived in Fargo, ND, 2014 – 2018", "- Grew up near Fargo, ND", "- Born and raised in Fargo", "- Based in Fargo, ND", "- Lives an hour from Fargo",
                "- Home: Fargo, ND", "- Fargo native", "- I am a firmware engineer based in Fargo", "- Firmware engineer based in Fargo, ND",
                "Jordan Ellis, Fargo, ND, jordan@example.com", "@ Fargo, ND · jordan@example.com · 701 555 0142",
                "- **Prairie Avionics,** Firmware Engineer, Fargo, ND, Aug 2012 – Jun 2017", "- Remote Sensing Engineer, Fargo, ND, 2012 – 2017",
                "- Prairie Avionics, Firmware Engineer, Fargo, ND area, 2012 – 2017", "### Prairie Avionics | Greater Fargo, ND | 2012 – 2017", "- Prairie Avionics, Fargo-Moorhead, ND, 2012 – 2017",
                "### Prairie Avionics | 2012 – 2017\n#### Engineer | Fargo, ND metro area\n- Built it.",
                "- Engineer at Prairie Avionics, Fargo, ND, 2012 to 2017", "- Prairie Avionics (Fargo, ND), 2012 – 2017",
                "### Prairie Avionics, Fargo, ND, 2012 – 2017", "### Plant Engineer in Fargo, ND | 2012 – 2017", "### Prairie Avionics | Fargo, ND\nCustomer Success Manager, 2012 – 2017",
                "### Prairie Avionics | 2012 – 2020\n#### Engineer | Fargo, ND | 2012 – 2017\n- Built it.\n#### Lead | Remote | 2017 – 2020",
                "### Prairie Avionics | Fargo, ND (Hybrid)\n03/2012 – 06/2017", "### Prairie Avionics | Fargo, ND | 2012 – Present"):
            for text in ("I lived in Fargo for four years.", "I have lived in North Dakota."):
                with self.subTest(source, text=text):
                    self.assertEqual(checks.tie_warnings(text, source, "Fargo, ND", "Letter", []), [])

    def test_a_job_there_backs_no_longer_than_it_ran(self):
        old, on = "- Prairie Avionics, Fargo, ND, 2004 – 2006\n- Teton Drives, Dayton, OH, 2007 – 2026", "- Prairie Avionics, Fargo, ND, 2015 – Present"
        for text, source, backed in (
                ("I have been living in Fargo since 2015.", old, False), ("I have lived in Fargo for ten years.", old, False),
                ("I have lived in Fargo for over a decade.", old, False), ("For ten years, I lived in Fargo.", old, False),
                ("I know Fargo, where I lived for ten years.", old, False), ("I lived in Fargo for two years.", old, True), ("I lived in Fargo.", old, True),
                ("I lived in Fargo, and I have built robots for ten years.", old, True),
                ("I have been living in Fargo since 2015.", on, True), ("I have been living in Fargo since 2012.", on, False),
                ("I have been living in Fargo since 2015.", "- Prairie Avionics, Fargo, ND, 2015 – 2018\n- Teton Drives, Dayton, OH, 2018 – 2026", False),
                ("I have been living in Fargo since 2015.", "- Prairie Avionics, Fargo, ND, 2014 – 2026", True),
                ("I have lived in Fargo for ten years.", on, True), ("I have lived in Fargo for thirty years.", on, False),
                # Two jobs there add up, and your address says it for however long.
                ("I have lived in Fargo for ten years.", "- Prairie Avionics, Fargo, ND, 2004 – 2009\n### Holt Foods | Fargo, ND\n2009 – 2014", True),
                ("I have lived in Fargo for thirty years.", "Jordan Ellis | Fargo, ND | jordan@example.com", True)):
            with self.subTest(text, source=source):
                self.assertEqual(checks.tie_warnings(text, source, "Fargo, ND", "Letter", [], today=date(2026, 1, 1)) == [], backed)

    def test_a_town_by_its_states_two_letters_is_in_that_state(self):
        for line, text, backed in (
                ("Jordan Ellis | Madison, WI | jordan@example.com", "I have lived in Wisconsin for ten years.", True),
                ("Jordan Ellis | Madison, WI 53703 | (555) 010-0142", "I have lived in Wisconsin for ten years.", True),
                ("Jordan Ellis | Madison, Wisconsin | jordan@example.com", "I have lived in Wisconsin for ten years.", True),
                ("- Family near Madison, WI", "I have family in Wisconsin.", True), ("- Family near Madison, WI", "I have friends in Wisconsin.", False),
                ("Jordan Ellis | Fargo, ND | jordan@example.com", "I have lived in Wisconsin for ten years.", False),
                ("Jordan Ellis | Madison, WI | jordan@example.com", "I have lived in Middleton for ten years.", False),
                ("Jordan Ellis | wired, wi and jordan@example.com", "I have lived in Wisconsin for ten years.", False)):
            with self.subTest(line, text=text):
                self.assertEqual(checks.tie_warnings(text, line, "Middleton, WI", "Letter", []) == [], backed)

    def test_a_long_row_takes_no_longer_a_word(self):
        for piece in ("I have family and friends and a home near Dayton and ", "my sister and my brother and my friends and "):
            assert_linear(self, lambda size, piece=piece: checks.tie_warnings((piece * (size // len(piece) + 1))[:size], "", self.DAYTON, "Letter", []),
                          200 * len(piece))
        for piece in ("### Prairie Avionics | Fargo, ND\n", "### A, Fargo\nB, Fargo\n", "Fargo, ND\n", "12 Oak, ", "#### Lead | Fargo\n", "# J\n\nFargo\n\n"):
            with self.subTest(piece):
                assert_linear(self, lambda size, piece=piece: checks.tie_warnings("I lived in Dayton.", ("### Dayton, OH\n" + piece * (size // len(piece) + 1))[:size],
                                                                                  self.DAYTON, "Letter", []), 200 * len(piece))


class WhereTheJobIs(unittest.TestCase):
    """#872: the country and the job's own town and state, from its location field."""

    KNOWN = (
        ("I can work anywhere in the United States.", ""),
        ("I live an hour from Duluth and can be there three days a week.", DULUTH),
        ("I live an hour from Duluth.", "Hybrid - Duluth, Minnesota, United States"),
        ("I can move to Duluth, MN, next month.", DULUTH),
        ("I can move to Duluth, Minnesota.", DULUTH),
        ("I have family in Minnesota.", DULUTH),
        ("I am near the Duluth office twice a week.", DULUTH),
        ("I live in Duluth.", "Duluth"),
        ("I would move to New York.", "New York, NY"),
        ("I can be in Fargo or Duluth.", "Duluth, MN | Fargo, ND"),
    )
    STILL = (
        ("I live an hour from Fargo.", DULUTH, "Fargo"),
        ("I live an hour from Duluth.", "", "Duluth"),
        ("I live an hour from Duluth.", "Remote - US", "Duluth"),
        ("I have family in Iowa.", DULUTH, "Iowa"),
        ("I would like to work on Tern.", DULUTH, "Tern"),
        ("I have worked with Renesas encoders.", DULUTH, "Renesas"),
        ("I run Kubernetes in Duluth.", DULUTH, "Kubernetes"),
        # A town's name that's a tool's too, said as one.
        ("I have used Phoenix for years.", "Phoenix, AZ", "Phoenix"),
        ("I have six years of experience in Phoenix.", "Phoenix, AZ", "Phoenix"),
        ("I sold to Duluth Trading.", DULUTH, "Duluth"),
        # A location field is the board's text, and vouches for a town only.
        ("I would like to work on Tern.", "Duluth, MN, Tern", "Tern"),
    )

    # What a sentence says of living near the job, moving there or being there, and nothing else, is let by.
    LIVING = (
        ("I live in Duluth.", DULUTH),
        ("I live near Duluth, MN.", DULUTH),
        ("I currently live about 40 minutes from Duluth.", DULUTH),
        ("I'm based in the Duluth area.", DULUTH),
        ("I am within commuting distance of Duluth and can start in May.", DULUTH),
        ("I have lived in Minnesota since 2015.", DULUTH),
        ("I grew up in Duluth.", DULUTH),
        ("I do not live in Duluth, but I can move there.", DULUTH),
        ("My family lives in Duluth.", DULUTH),
        ("I am moving to Duluth in June.", DULUTH),
        ("I am open to relocating to Duluth for this role.", DULUTH),
        ("I would be happy to move to Duluth if you need it.", DULUTH),
        ("Yes, I can relocate to Minnesota within six weeks.", DULUTH),
        ("Happy to move to Duluth.", DULUTH),
        ("I can commute to Duluth every day.", DULUTH),
        ("I can travel to Duluth twice a month at my own expense.", DULUTH),
        ("I can work on site in Duluth four days a week.", DULUTH),
        ("I could be at your Duluth office two days a week.", DULUTH),
        ("I am willing to work in Duluth.", DULUTH),
        ("The drive to Duluth takes an hour.", DULUTH),
        ("I have used Python for years and live an hour from Duluth.", DULUTH),
        ("I can travel anywhere in the United States.", ""),
        ("I live in the United States.", ""),
        ("I would like to live in Ada.", "Ada, OK"),
        # Seen in letters: your own town, which your sources name, and how near the job's is.
        ("I live in Madison, close to Duluth, and four days a week in the office works for me.", DULUTH),
        ("I am in Madison, within reach of Duluth.", DULUTH),
        ("I live an hour\nfrom Duluth, and can be there\nany day.", DULUTH),
        ("I would move to New\nYork.", "New York, NY"),
        ("I live in Duluth.\n\nI built a rig in Madison and tested it there.", DULUTH),
        ("I live in Madison, Wisconsin, about an hour from Duluth, and the hybrid schedule suits me.", DULUTH),
        # The place opens its clause (#910).
        ("So Duluth is the site I'd work from.", DULUTH),
        ("Yes. Duluth, MN is the office I would work from, three days a week.", DULUTH),
        ("Duluth is where I'd like to live.", DULUTH),
        # What a later line says of "its" or "that" lab is as likely another's.
        ("I can relocate to Duluth. Northbridge Robotics builds warehouse robots, and I ran its test lab.", DULUTH),
    )
    # Of those, the ones that claim a tie to the place, which is worth a look of its own (ATieToTheTown).
    TIES = ("I have lived in Minnesota since 2015.", "I grew up in Duluth.", "My family lives in Duluth.")
    # Every other clause that names one says something of you, so it's held to your sources as any name is: work, a team,
    # a licence, a degree, a language, service, or anything that isn't plain (cycle 2's review).
    CLAIMS = (
        ("I ran a plant in Duluth.", DULUTH),
        ("I led a team of 7 engineers in Duluth.", DULUTH),
        ("I worked in the Duluth plant.", DULUTH),
        ("I am licensed in Minnesota.", DULUTH),
        ("I have a degree from Minnesota.", DULUTH),
        ("I program in Ada.", "Ada, OK"),
        ("I can program in Ada.", "Ada, OK"),
        ("I can work in Ada.", "Ada, OK"),
        ("I moved to Ada in 2019.", "Ada, OK"),
        ("I would love to get back to Ada.", "Ada, OK"),
        ("I moved the line from C to Ada.", "Ada, OK"),
        ("I served in the United States military.", ""),
        ("I can work with the United States military.", ""),
        ("I sold drives across the United States.", ""),
        ("I am in the Duluth office.", DULUTH),
        ("I am based in the Duluth plant.", DULUTH),
        ("I am a licensed engineer in Duluth.", DULUTH),
        ("I studied near Duluth.", DULUTH),
        ("I opened an office an hour from Duluth.", DULUTH),
        ("I know the Duluth plant.", DULUTH),
        ("I can run the Duluth plant.", DULUTH),
        ("The plant I ran is an hour from Duluth.", DULUTH),
        ("I ran the plant where I live in Duluth.", DULUTH),
        ("I live in Duluth, where I ran the plant.", DULUTH),
        ("I live in Duluth and ran the plant.", DULUTH),
        ("I live in Duluth and have worked there for nine years.", DULUTH),
        ("I live in Duluth. I ran the plant there.", DULUTH),
        ("I live in Duluth running a plant.", DULUTH),
        ("Duluth is the site I ran.", DULUTH),
        ("Duluth is the site I'd work from while I ran the plant.", DULUTH),
        ("Duluth is the plant I'd work from as its lead.", DULUTH),
        ("So Duluth is the site I'd work from. I managed its plant.", DULUTH),
        ("Duluth is where I'd like to live. For six years I ran that plant.", DULUTH),
        ("I know Duluth is the site I'd run.", DULUTH),
        # A line cut anywhere is the same sentence.
        ("I live in Duluth\nand ran the plant.", DULUTH),
        ("I live in Duluth.\nI ran the plant there.", DULUTH),
        ("I travel to Duluth every week to run the plant.", DULUTH),
        ("I commute to Duluth for my job.", DULUTH),
        ("I commute to the Duluth plant.", DULUTH),
        ("I relocated to Duluth to lead a team.", DULUTH),
        ("I lived in Duluth as the plant's lead.", DULUTH),
        ("I am in Minnesota's bar.", DULUTH),
        ("I am in Robotics, close to Duluth's plant.", DULUTH),
        ("I ran plants in Madison, close to Duluth.", DULUTH),
        ("I ran the plant where I live in Madison, close to Duluth.", DULUTH),
        ("I live in Duluth, and the plant I ran works for me.", DULUTH),
        ("I live an hour from Duluth and I run a plant in Duluth.", DULUTH),
    )

    def test_a_clause_about_living_there_is_let_by(self):
        for text, location in self.LIVING:
            for check in (answer, letter):
                with self.subTest(text, check=check.__name__):
                    self.assertEqual([said for found in check(text, location) for said in found if "terms" in said], [])

    def test_a_claim_about_a_place_is_held_to_your_sources(self):
        for text, location in self.CLAIMS:
            with self.subTest(text):
                self.assertTrue([error for error in answer(text, location)[0] if "terms" in error])
                self.assertTrue([warning for warning in letter(text, location)[1] if "terms" in warning])

    def test_a_long_row_takes_no_longer_a_word(self):
        """Read near, not back: twice the row is about twice the time."""
        row = "I live an hour from Duluth every every every week and "
        for piece in (row, "Duluth is the site I'd work from every week "):
            assert_linear(self, lambda size, piece=piece: checks.set_aside_places((piece * (size // len(piece) + 1))[:size], DULUTH), 200 * len(piece))

    def test_an_answer_and_a_letter_may_say_where_the_job_is(self):
        for text, location in self.KNOWN:
            for check in (answer, letter):
                with self.subTest(text, check=check.__name__):
                    self.assertEqual([said for found in check(text, location) for said in found if "terms" in said], [])

    def test_any_other_place_or_name_is_held_to_your_sources(self):
        for text, location, named in self.STILL:
            with self.subTest(text, location=location):
                self.assertTrue(any(named in error for error in answer(text, location)[0]))
                self.assertTrue(any(named in warning for warning in letter(text, location)[1]))

    def test_the_employers_name_and_pay_still_block(self):
        self.assertTrue(answer("I have run Larkspur Devices for years.")[0])
        self.assertTrue(answer("I would like $165,000.")[0])

    def test_a_resume_isnt_told_where_the_job_is(self):
        found = checks.check_drafts({"resume.md": f"{RESUME}\n- I live an hour from Duluth.\n"}, CFG, SOURCES, corpus.RIVERA.record,
                                    *corpus.RIVERA.resume_role, POSTING, location=DULUTH)["resume.md"]
        self.assertTrue(any("Duluth" in error for error in found[0]))

    def test_a_drafted_answer_is_checked_with_the_jobs_place(self):
        job = {"company": "Larkspur Devices", "title": "Staff Firmware Engineer", "location": DULUTH}
        errors, _ = answers._check("I live an hour from Duluth.", {"limit": None, "unit": None}, job, CFG, SOURCES, None, POSTING)
        self.assertEqual(errors, [])


class WhatABlockedAnswerIsTold(unittest.TestCase):
    """#872: it never offers to approve a word the posting alone uses."""

    def test_a_word_of_the_postings_is_only_taken_out(self):
        for text in ("I have worked with Renesas encoders.", "Kubernetes was most of my last year."):
            with self.subTest(text):
                (error,), _ = answer(text)
                self.assertNotIn("approved-terms.txt", error)
                self.assertIn("Take them out", error)

    def test_a_word_of_your_own_may_still_be_approved(self):
        (error,), _ = answer("I have worked with Zephyr.")
        self.assertIn("approved-terms.txt", error)
        errors, _ = answer("I have worked with Zephyr and Renesas encoders.")
        self.assertEqual(["Zephyr" in error for error in errors if "approved-terms.txt" in error], [True])
        self.assertEqual(["Renesas" in error for error in errors if "approved-terms.txt" not in error], [True])

    def test_the_prompt_asks_for_nothing_the_check_blocks(self):
        prompt = " ".join((support.CODE_ROOT / "tools/pyrite/answer_questions.md").read_text(encoding="utf-8").split())
        self.assertNotIn("may give what the posting says about it", prompt)
        self.assertRegex(prompt, r"question about pay[^.]*leave")


class WhatALetterDenies(unittest.TestCase):
    """#871: a gap plainly denied is what the letter's rules ask for, so it's for you to read and not for another call."""

    GAP = "I have not used Renesas encoders."

    def asks(self, text, location=DULUTH):
        errors, warnings = letter(text, location)
        self.assertEqual(errors, [])
        return warnings, checks.polish_requests({"warnings": warnings, "overlap": None})

    def test_a_denied_term_warns_and_starts_no_call(self):
        for text in (self.GAP, f"{self.GAP} I live an hour from Duluth.", "I have never run Kubernetes.",
                     "I have not used Protobuf, Kubernetes or Renesas encoders."):
            with self.subTest(text):
                warnings, asks = self.asks(text)
                self.assertEqual(len(warnings), 1, warnings)
                self.assertTrue(re.search("Renesas|Kubernetes", warnings[0]))
                self.assertEqual(asks, [])

    def test_a_claimed_term_warns_and_starts_the_call(self):
        for text in ("I have used Renesas encoders.", f"{self.GAP} I like Renesas encoders all the same.",
                     "I have not only used Renesas encoders, I chose them.", "I have used Protobuf, Kubernetes and Renesas encoders."):
            with self.subTest(text):
                warnings, asks = self.asks(text)
                self.assertEqual(asks, warnings)
                self.assertIn(NAMED, warnings[0])

    def test_one_of_each_is_told_apart(self):
        warnings, asks = self.asks("I have not used Renesas encoders, but I have run Kubernetes.")
        self.assertEqual(len(warnings), 2, warnings)
        self.assertEqual(len(asks), 1)
        self.assertIn("Kubernetes", asks[0])
        self.assertNotIn("Renesas", asks[0])

    def test_a_name_you_never_use_still_blocks(self):
        for text in (f"I have not worked on {support.CONFIDENTIAL}.", f"I worked on {support.CONFIDENTIAL}."):
            with self.subTest(text):
                self.assertTrue(letter(text)[0])

    def test_a_folders_check_passes_the_place_on(self):
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made) / "app"
            shutil.copytree(corpus.checks.ROOT / "applications/2026-11-acme-robotics-principal-robotics-software-engineer", folder)
            path = folder / "cover-letter.md"
            path.write_text(path.read_text(encoding="utf-8").replace("I would welcome", f"{self.GAP} I live an hour from Duluth. I would welcome"),
                            encoding="utf-8")
            report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer", location=DULUTH)
        self.assertEqual([warning for warning in checks.polish_requests(report) if "Cover letter" in warning], [])


if __name__ == "__main__":
    unittest.main()
