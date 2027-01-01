"""Which jobs outside your area are close matches (moving.py): many of the words you listed, a senior enough title, and an
employer that doesn't rule out someone who'd have to move. Read by plain code from the posting, and never stored."""
import copy
import unittest
from unittest import mock

import support

from pyrite import moving, pipeline, score, store

assert support  # imported first, for the throwaway workspace

HELPS = [
    "Relocation assistance provided", "- Relocation Assistance: Provided for eligible roles.", "We offer relocation assistance to new employees.",
    "Relocation support may be provided for certain situations, based on business need.", "Relocation assistance is available.",
    "We use a hybrid work model of 3 days in the office per week and offer relocation assistance to new employees.",
    "You may be eligible for a stipend to subsidize relocation costs", "We are open to relocation!", "Relocation: Yes",
    "- Relocation: May be provided on a case-to-case basis.", "A generous relocation package", "Paid relocation", "Relocation bonus",
    "This position is eligible for relocation.", "We'll help you relocate to Springfield.", "We will cover your relocation expenses.",
    "Must be based near Springfield, or willing to relocate (relocation assistance provided).", "Relocation benefits are offered for this role.",
    "RELOCATION ASSISTANCE AVAILABLE", "Relocation reimbursement up to $10,000", "Not local? We offer relocation assistance.",
    "Relocation assistance is not limited to senior staff.", "Relocation support is available for candidates not already local.",
    "We offer relocation assistance for new hires, and this role isn’t available remotely.", "Relocation Assistance",
    "Visa sponsorship is not available, relocation assistance is available.", "Is relocation offered for this role? Yes",
    "We do not offer sponsorship but do offer relocation assistance.", "No matter where you live, we offer relocation assistance.",
    "If you are not based in Springfield, we provide relocation support.", "Not local yet? We’re open to relocating you.",
]
LOCAL_ONLY = [
    "Local candidates only.", "Candidates must be local; relocation is not provided", "Springfield, IL (Onsite / Local Candidates Required)",
    "Relocation assistance will not be provided for this role.", "This position does not offer housing or relocation assistance.",
    "No relocation.", "No relocation assistance is available", "Relocation: No", "Relocation is not available for this position.",
    "This role is not eligible for relocation.", "We are unable to offer relocation assistance.", "We can't offer relocation.",
    "Relocation assistance or visa sponsorship will not be provided for this role.", "We are only considering local candidates.",
    "Candidates must currently live in the greater Springfield area.", "Must already reside within commuting distance of Springfield.",
    "Relocation expenses won’t be covered.", "Without relocation assistance", "Relocation is not offered", "Relocation not provided",
    "We only consider candidates who live in the Springfield area.", "Relocation Assistance Provided: No", "Relocation Available: No",
    "Relocation offered: No", "Relocation assistance: Not provided", "Is relocation offered for this role? No", "Relocation: Not available",
    "Relocation assistance is currently unavailable.", "Relocation costs are the responsibility of the candidate.",
    "Neither relocation nor sponsorship is offered.", "Must be local to Springfield, IL.", "We are only able to consider local candidates.",
    "We do not provide housing, visa sponsorship, or relocation assistance.", "Candidates are responsible for their own relocation costs.",
]
SILENT = [
    "", "Work with our controls team.", "This is not a remote or hybrid position and will require relocation if not already local to Springfield.",
    "Must be willing to relocate to Springfield if not already local – remote or hybrid work not considered",
    "Must live in, or relocate to, the assigned region", "Must be located within the United States", "Must reside in the United States.",
    "You administer relocation packages for new hires.", "Experience with relocation administration", "Our office is relocating to Springfield.",
    "This position is based in Springfield and will require full time relocation to Shelbyville in 2027.",
    "Relocate firmware images in memory.", "Local candidates and those who'd move are both welcome.", "Support local candidates for office.",
    "Relocation will be required if not already local to the area", "Relocation is not required.", "You'll build not only local prototypes but products.",
    "This position requires relocation to Springfield if not already local – remote or hybrid work not considered",
    "Relocation assistance programs are among the products our software runs.",
    "Must currently reside in the United States.", "Candidates must be local or willing to relocate.", "No relocation required.",
    "Relocation is not a requirement.", "Remote work is not available and relocation is mandatory.", "You won't have to pay for relocation.",
    "We only hire people who live our values.", "Must be open to relocation.", "Are you open to relocation?",
    "Support the relocation of test equipment.", "Local to Springfield (or open to relocation)", "You do not need to relocate for this role.",
]


class Employer(unittest.TestCase):
    def test_each_way_of_saying_it_is_read(self):
        for wanted, said in ((moving.HELPS, HELPS), (moving.LOCAL_ONLY, LOCAL_ONLY), (moving.SILENT, SILENT)):
            for text in said:
                with self.subTest(text=text):
                    self.assertEqual(moving.employer(f"About the team. We build robots.\n{text}\nApply today.")["says"], wanted)

    def test_a_no_beats_a_yes_and_the_sentence_is_quoted(self):
        said = moving.employer("Our US offices offer relocation assistance.\n- Relocation assistance will not be provided for this role.\nApply.")
        self.assertEqual(said, {"says": moving.LOCAL_ONLY, "quote": "Relocation assistance will not be provided for this role."})
        self.assertEqual(moving.employer("We build robots."), {"says": moving.SILENT, "quote": ""})
        self.assertEqual(moving.employer(None), {"says": moving.SILENT, "quote": ""})

    def test_a_long_posting_takes_no_time(self):
        for piece in ("relocation ", "local candidates ", "must live ", "no ", "x", " ", "we offer "):
            with self.subTest(piece=piece):
                support.assert_linear(self, lambda size, piece=piece: moving.employer(piece * (size // len(piece))), 8000)


def config(**scoring):
    cfg = copy.deepcopy(store.load_config())
    cfg["scoring"]["keywords"] = [["firmware", 10], ["controls", 10], ["simulation", 10], [r"\bc\+\+", 10], ["python", 10]]
    cfg["scoring"]["flags"] = [["PhD required", r"ph\.?d\.? required", 10], ["Relocation expected", "must relocate", 10],
                               ["No visa sponsorship", "no sponsorship", 0]]
    cfg["scoring"].update(scoring)
    return cfg


def job(title="Principal Firmware Engineer", kind=score.ELSEWHERE, track="Embedded, controls and simulation"):
    return {"id": 1, "title": title, "location_kind": kind, "track": track}


CLOSE = "Firmware, controls and simulation in Python."


class Worth(unittest.TestCase):
    def test_only_a_job_outside_your_area_is_asked_about(self):
        for kind in ("local", "remote", "unknown", "", None):
            self.assertIsNone(moving.worth_moving(job(kind=kind), CLOSE, config()))

    def test_one_that_asks_for_much_of_your_list_is_close(self):
        said = moving.worth_moving(job(), CLOSE, config())
        self.assertTrue(said["close"])
        self.assertEqual(said["why"], ["asks for 4 things you listed"])
        self.assertEqual((said["against"], said["employer"]), ([], {"says": "silent", "quote": ""}))

    def test_one_that_asks_for_little_of_it_isnt_and_says_so(self):
        said = moving.worth_moving(job(), "Python.", config())
        self.assertFalse(said["close"])
        self.assertEqual([each["label"] for each in said["against"]], ["Asks for less of what you listed"])

    def test_an_employer_that_helps_is_said_so_and_makes_no_poor_match_close(self):
        said = moving.worth_moving(job(), f"{CLOSE} We offer relocation assistance.", config())
        self.assertEqual((said["close"], said["why"][1]), (True, "says it helps you move"))
        self.assertFalse(moving.worth_moving(job(), "Python. We offer relocation assistance.", config())["close"])

    def test_a_role_type_that_needs_no_senior_word_is_held_to_fewer_words(self):
        said = "Firmware, controls and simulation."
        self.assertFalse(moving.worth_moving(job(), said, config())["close"])
        self.assertTrue(moving.worth_moving(job("Technical Program Manager", track="Technical program and product"), said, config())["close"])

    def test_one_that_wants_local_people_isnt_close_however_well_it_matches(self):
        said = moving.worth_moving(job(), f"{CLOSE} Local candidates only.", config())
        self.assertFalse(said["close"])
        self.assertEqual(said["against"], [{"label": "Wants local candidates", "detail": "Local candidates only."}])
        said = moving.worth_moving(job(), f"{CLOSE} No relocation assistance.", config())
        self.assertEqual(said["against"], [{"label": "Won't pay for a move", "detail": "No relocation assistance."}])

    def test_a_flag_that_costs_points_counts_against_it_but_being_told_to_move_doesnt(self):
        said = moving.worth_moving(job(), f"{CLOSE} PhD required.", config())
        self.assertFalse(said["close"])
        self.assertEqual(said["against"], [{"label": "PhD required", "detail": "PhD required."}])
        self.assertTrue(moving.worth_moving(job(), f"{CLOSE} You must relocate. No sponsorship.", config())["close"])

    def test_a_flag_isnt_let_off_for_a_sentence_that_also_speaks_of_moving(self):
        self.assertFalse(moving.worth_moving(job(), f"{CLOSE} PhD required; relocation assistance is offered.", config())["close"])

    def test_how_near_the_bar_each_kind_is_held(self):
        """Forty points at most count, so 36 is the least here, and 24 for a role type that needs no senior word."""
        for points, senior, lead in ((36, True, True), (35, False, True), (24, False, True), (23, False, False)):
            cfg = config(keywords=[["firmware", points], ["kafka", 60]])
            with self.subTest(points=points):
                self.assertEqual(moving.worth_moving(job(), "Firmware.", cfg)["close"], senior)
                self.assertEqual(moving.worth_moving(job("Head, Firmware", track="Engineering leadership"), "Firmware.", cfg)["close"], lead)

    def test_once_judged_the_verdict_says_more_than_the_words(self):
        for fit, said, close in (("skip", CLOSE, False), ("stretch", CLOSE, False), ("good", "Python.", True), ("strong", "Python.", True)):
            with self.subTest(fit=fit):
                read = moving.worth_moving({**job(), "fit": fit, "fit_reason": "It wants a chemist."}, said, config())
                self.assertEqual(read["close"], close)
                if close:
                    self.assertEqual(read["why"], [f"judged a {fit} fit"])
                else:
                    self.assertEqual(read["against"], [{"label": f"Judged a {fit}", "detail": "It wants a chemist."}])
        said = moving.worth_moving({**job(), "fit": "strong"}, "Python. Local candidates only.", config())
        self.assertFalse(said["close"], "Nobody there would take someone who has to move")

    def test_a_title_with_no_senior_word_isnt_close_where_its_role_type_wants_one(self):
        said = moving.worth_moving(job("Firmware Engineer"), CLOSE, config())
        self.assertFalse(said["close"])
        self.assertEqual([each["label"] for each in said["against"]], ["No senior word in the title"])
        leads = job("Head, Firmware", track="Engineering leadership")
        self.assertTrue(moving.worth_moving(leads, CLOSE, config())["close"])

    def test_a_short_list_of_words_can_still_be_matched(self):
        """The bar is a share of what your list could give, up to the cap, so a list of two words isn't held to 24 points."""
        cfg = config(keywords=[["firmware", 3], ["controls", 3]])
        self.assertTrue(moving.worth_moving(job(), "Firmware controls.", cfg)["close"])
        self.assertFalse(moving.worth_moving(job(), "Firmware.", cfg)["close"])

    def test_with_no_words_listed_theres_nothing_to_judge_by_until_a_run_has(self):
        for words in ([], [["firmware", 0]], [["firmware", -5]]):
            self.assertIsNone(moving.worth_moving(job(), CLOSE, config(keywords=words)))
        self.assertTrue(moving.worth_moving({**job(), "fit": "strong"}, CLOSE, config(keywords=[]))["close"])
        self.assertFalse(moving.worth_moving({**job(), "fit": "skip"}, CLOSE, config(keywords=[]))["close"])

    def test_a_posting_read_once_isnt_read_again_until_its_words_or_yours_change(self):
        with mock.patch.object(score, "asks_for", wraps=score.asks_for) as asked:
            text = f"{CLOSE} Read once."
            for _ in range(3):
                moving.worth_moving(job(), text, config())
            self.assertEqual(asked.call_count, 1)
            moving.worth_moving(job(), f"{text} Changed.", config())
            self.assertFalse(moving.worth_moving(job(), text, config(keywords=[["kafka", 30]]))["close"])
            self.assertEqual(asked.call_count, 3)

    def test_a_job_with_no_text_or_a_broken_setting_is_answered(self):
        self.assertFalse(moving.worth_moving(job(), None, config())["close"])
        self.assertTrue(moving.worth_moving(job(), CLOSE, config(keywords=[["(", 5], ["firmware", 10], ["controls", 10], ["simulation", 10]]))["close"])
        moving.worth_moving({"location_kind": score.ELSEWHERE}, "\ud800 firmware", config())


class Line(unittest.TestCase):
    def test_a_run_judges_close_matches_first_among_the_far_ones(self):
        def far(number, points, text):
            return {"id": number, "title": "Principal Firmware Engineer", "track": "Embedded, controls and simulation", "description": text,
                    "location_kind": score.ELSEWHERE, "score": points, "rank": points, "priority": 0, "decide_soon": False,
                    "your_town": False, "fit": None}
        near = [{**far(number, 90, ""), "location_kind": "remote"} for number in range(10, 30)]
        jobs = [*near, far(1, 75, "Python."), far(2, 75, f"{CLOSE} Local candidates only."), far(3, 60, CLOSE), far(4, 55, CLOSE)]
        line = [each["id"] for each in pipeline.judging_line(jobs, config(), 10)]
        self.assertEqual([number for number in line if number < 10], [3, 4])


if __name__ == "__main__":
    unittest.main()
