"""Whether a page gives a person a title (pairing.py). A wrong name is worse than none, so most of these are texts that hold
both and give the title to somebody else, or to nobody."""
import itertools
import unittest

from support import assert_linear

from pyrite.pairing import given

NAME, TITLE, EMPLOYER = "Dana Okafor", "Director of Controls", "acme"

# Each has the name and the title, and doesn't say the one holds the other now.
NOT_THEIRS = (
    "2026. Acme leadership: Sam Lee, Director of Controls\nDana Okafor\nDirector of Sales",
    "2026 Acme team\nDirector of Controls\nSam Lee\nDirector of Sales\nDana Okafor",
    "2026 Acme team\nSam Lee\nDirector of Controls\nDana Okafor\nDirector of Sales",
    "2026 Acme team\nDirector of Sales\nDana Okafor\nDirector of Controls\nSam Lee",
    "Acme 2026\n\n### Director of Sales\nDana Okafor\n\n### Director of Controls\nSam Lee",
    "Acme 2026\n**Director of Sales:** Dana Okafor\n**Director of Controls:** Sam Lee",
    "Acme 2026\n- Director of Sales: Dana Okafor\n- Director of Controls: Sam Lee",
    "Acme 2026: Director of Sales Dana Okafor, Director of Controls Sam Lee",
    "Acme 2026: Director of Sales - Dana Okafor; Director of Controls - Sam Lee",
    "Acme 2026: Director of Sales: Dana Okafor, Director of Controls: Sam Lee",
    "| Title | Name |\n|---|---|\n| Director of Sales | Dana Okafor |\n| Director of Controls | Sam Lee |",
    "Acme (2026) named Sam Lee to succeed Dana Okafor as Director of Controls.",
    "Sam Lee succeeds Dana Okafor as Director of Controls at Acme (2026).",
    "Sam Lee takes over from Dana Okafor as Director of Controls at Acme (2026).",
    "Sam Lee replaces Dana Okafor as Acme's Director of Controls in 2026.",
    "Sam Lee will replace Dana Okafor as Acme's Director of Controls in 2026.",
    "Acme 2026: Sam Lee is taking over for Dana Okafor as Director of Controls.",
    "Acme 2026: Sam Lee, who follows Dana Okafor as Director of Controls, said",
    "Sam Lee, hired by Dana Okafor as Director of Controls at Acme in 2026",
    "Sam Lee joined Dana Okafor as Director of Controls at Acme in 2026",
    "2026: Dana Okafor, Zenith's Director of Controls, visited Acme",
    "2026: Dana Okafor and Acme Director of Controls Sam Lee spoke",
    "2026: Dana Okafor and Director of Controls Sam Lee of Acme spoke",
    "2026: hosted by Dana Okafor and Acme's Director of Controls, Sam Lee",
    "2026: Dana Okafor joined Acme's Director of Controls Sam Lee on stage",
    "2026: Dana Okafor joined the Director of Controls at Acme for a talk",
    "2026: Dana Okafor works at Acme as a Director of Controls assistant",
    "2026: Dana Okafor, Director of Controls' chief of staff at Acme",
    "2026: Dana Okafor, the Director of Controls assistant at Acme",
    "2026: Dana Okafor, acting Director of Controls at Acme",
    "2026: Dana Okafor, then Director of Controls at Acme, said in 2019",
    "2026: Dana Okafor, once Director of Controls at Acme",
    "2026: Dana Okafor, who had been Director of Controls at Acme",
    "2026: Acme is looking for a Director of Controls. Dana Okafor posted it.",
    "2026: Acme is hiring a Director of Controls\nDana Okafor, recruiter",
    "2026: Posted: Director of Controls, Dana Okafor recruiting, Acme",
    "2026: Dana Okafor applied to be Director of Controls at Acme",
    "Dana Okafor would be Director of Controls at Acme (2026)",
    "Is Dana Okafor the Director of Controls at Acme? The page (2026) gives no title.",
    "2026: Dana Okafor, Director of Controls Engineering at Acme",
    "2026: Dana Okafor, Director of Controls Sales at Acme",
    "2026: Dana Okafor, Assistant to Acme's Director of Controls",
    "2026 Acme: Sam Lee - Director of Controls - Dana Okafor - Director of Sales",
    "2026 Acme: Sam Lee | Director of Controls | Dana Okafor | Director of Sales",
    "2026 Acme: Sam Lee Director of Controls Dana Okafor Director of Sales",
    "2026 Acme: 1. Sam Lee, Director of Controls 2. Dana Okafor, Director of Sales",
    "2026 Acme: Sam Lee, Director of Controls, and Dana Okafor, Director of Sales",
    "2026 Acme: Sam Lee, the Director of Controls, and Dana Okafor, Director of Sales",
    "2026 Acme: Sam Lee is Director of Controls and Dana Okafor is Director of Sales",
    "2026 Acme: Sam Lee is the Director of Controls, Dana Okafor is Director of Sales",
    "2026 Acme: Sam Lee is our Director of Controls and Dana Okafor leads sales",
    "2026 Acme: Sam Lee is the Director of Controls and Dana Okafor the Director of Sales",
    "2026 Acme: Sam Lee became the Director of Controls; Dana Okafor became head of sales",
    "2026 Acme: Sam Lee serves as the Director of Controls, and Dana Okafor runs sales",
    "2026 Acme: Sam Lee was named the Director of Controls and Dana Okafor was named CFO",
)
# They hold it no more, or may not.
LEFT = (
    "2026: Dana Okafor (Director of Controls, 2015-2019), Acme",
    "Dana Okafor, Director of Controls at Acme from 2015 to 2019. 2026",
    "2026: The late Dana Okafor, Director of Controls at Acme",
    "2026: In memory of Dana Okafor, Director of Controls at Acme",
)
# They hold it at another employer.
ELSEWHERE = (
    "In 2026 Acme's Sam Lee told Dana Okafor, Director of Controls at Zenith, that",
    "Dana Okafor (Director of Controls at Zenith) interviewed Acme's CEO, 2026",
    "2026: Acme customer Dana Okafor, Director of Controls, Zenith Foods",
    "2026: Dana Okafor, Director of Controls, Zenith | Acme conference",
)
# The ways a page gives someone their title.
THEIRS = (
    "2026 Acme team\nDirector of Sales\nSam Lee\nDirector of Controls\nDana Okafor",
    "Acme 2026\n**Director of Controls:** Dana Okafor\n**CTO:** Sam Lee",
    "Director of Controls: Dana Okafor (Acme, 2026)",
    "Acme 2026: Dana Okafor, PhD, Director of Controls",
    "Acme 2026: Dana Okafor, Ph.D., Director of Controls",
    "Acme 2026: Dana Okafor, P.E., Director of Controls",
    "Acme 2026: Dana Okafor (she/her), Director of Controls",
    "Acme 2026: Dana Okafor (she/her) - Director of Controls",
    "Dana Okafor has been Director of Controls at Acme since 2022. 2026",
    "Dana Okafor was promoted to Director of Controls at Acme in 2026",
    "Acme promoted Dana Okafor to Director of Controls in 2026",
    "Acme has appointed Dana Okafor as its new Director of Controls, 2026",
    "Dana Okafor, Acme's new Director of Controls, 2026",
    "Dana Okafor, Acme's current Director of Controls, 2026",
    "Dana Okafor joins Acme as Director of Controls (2026)",
    "Dana Okafor has joined Acme as Director of Controls (2026)",
    "Dana Okafor holds the title of Director of Controls at Acme (2026)",
    "Dana Okafor's title is Director of Controls. Acme 2026",
    "Dana Okafor's title is listed as \"Director of Controls\". Acme 2026",
    "Dana Okafor is listed as Director of Controls at Acme (2026)",
    "Dana Okafor is identified as the Director of Controls at Acme (2026)",
    "Dana Okafor is described as Director of Controls at Acme (2026)",
    "The page names Dana Okafor as Acme's Director of Controls (2026).",
    "Only one person is named: Dana Okafor, Director of Controls at Acme (2026).",
    "The page doesn't give a date, but it names Dana Okafor, Director of Controls at Acme.",
    "No publication date is shown, and it lists Dana Okafor, Director of Controls at Acme",
    "If you have questions, contact Dana Okafor, Director of Controls at Acme (2026).",
    "\"We don't stop there,\" said Dana Okafor, Director of Controls at Acme, 2026.",
    "\"We don't stop there.\" said Dana Okafor, Director of Controls at Acme, 2026.",
    "\"It isn't easy,\" says Dana Okafor, Director of Controls at Acme, 2026.",
    "Dana Okafor (Acme), Director of Controls, 2026",
    "Dana Okafor, Acme Inc., Director of Controls, 2026",
    "Dana Okafor | Acme | Director of Controls | 2026",
    "Dana Okafor, VP and Director of Controls, Acme 2026",
    "Dana Okafor, Vice President and Director of Controls, Acme 2026",
    "- Name: Dana Okafor; Title: Director of Controls; Employer: Acme; 2026",
    "Dana Okafor\n\nDirector of Controls\n\nDana joined Acme in 2026 from Zenith.",
    "Dana Okafor, Director of Controls at Acme, left the crowd laughing in 2026",
    "Dana Okafor, Director of Controls at Acme, who joined from Zenith in 2020 (2026)",
    "Dana Okafor, Director of Controls, Acme, 2026: the drive on the left",
    "The Director of Controls at Acme, Dana Okafor, spoke in 2026",
    "Acme's Director of Controls is Dana Okafor (2026)",
    "Dana Okafor: \"Director of Controls\", Acme 2026",
    "Speaker: Dana Okafor, Director of Controls at Acme Robotics (2026)",
    "Acme names Dana Okafor Director of Controls - Example News",
    "Dana Okafor, PE - Director of Controls - Acme | LinkedIn",
    "**Name:** Dana Okafor **Title:** Director of Controls, Acme **Reporting line:** Not stated",
)

PEOPLE = (("Dana Okafor", "Director of Controls"), ("Sam Lee", "Director of Sales"), ("Priya Nair", "Chief Technology Officer"))
HEADINGS = ("", "Our Leadership Team\n", "Acme leadership, 2026: ", "# Leadership\n\n", "Key Contacts\n")
# How a list sets a name beside its title, and one person from the next.
BESIDE = (", ", " - ", " \u2014 ", ": ", " | ", "\n", "\n\n", " ")
BETWEEN = ("\n", "\n\n", "; ", ". ", ", ", " and ", ", and ", "\n- ", "\n### ", " | ", " \u2022 ")


def lists(title_first, size):
    """The same people listed in each way, each with who is in it."""
    for people in itertools.permutations(PEOPLE, size):
        for heading, beside, between in itertools.product(HEADINGS, BESIDE, BETWEEN):
            yield people, heading + between.join(beside.join(reversed(person) if title_first else person) for person in people)


class Pairing(unittest.TestCase):
    def given(self, text, name=NAME, title=TITLE):
        return given(text, name, title, EMPLOYER)

    def test_a_title_that_isnt_given_to_them_isnt_theirs(self):
        for text in NOT_THEIRS:
            with self.subTest(text=text):
                self.assertEqual(self.given(text), [])

    def test_one_theyve_left_or_hold_elsewhere_says_so(self):
        for texts, mark in ((LEFT, "left"), (ELSEWHERE, "elsewhere")):
            for text in texts:
                with self.subTest(text=text):
                    found = self.given(text)
                    self.assertTrue(found and all(getattr(place, mark) for place in found), found)

    def test_the_ways_a_page_gives_someone_their_title(self):
        for text in THEIRS:
            with self.subTest(text=text):
                self.assertTrue(self.given(text))

    def test_no_list_ever_gives_someone_the_next_ones_title(self):
        wrong = []
        for title_first, size in itertools.product((False, True), (2, 3)):
            for people, text in lists(title_first, size):
                wrong += [(name, title, text) for name, _ in people for other, title in people if name != other and self.given(text, name, title)]
        self.assertEqual(wrong[:5], [], f"{len(wrong)} in all")

    def test_a_list_gives_each_their_own_where_its_plain(self):
        for title_first, size, beside, between in itertools.product((False, True), (2, 3), (", ", " - ", ": ", "\n"), ("\n\n", "\n- ")):
            for people, text in lists(title_first, size):
                if text == between.join(beside.join(reversed(person) if title_first else person) for person in people):
                    for name, title in people:
                        with self.subTest(text=text, name=name):
                            self.assertTrue(self.given(text, name, title))

    def test_a_long_page_is_read_quickly(self):
        for part in ("Dana Okafor, ", "Dana Okafor\nDirector of Controls\n", "Director of Sales, Sam Lee, ", "and ", "acme, ", "Dana Okafor and the "):
            with self.subTest(part=part):
                assert_linear(self, lambda n, part=part: given(part * n, NAME, TITLE, EMPLOYER), 500)


if __name__ == "__main__":
    unittest.main()
