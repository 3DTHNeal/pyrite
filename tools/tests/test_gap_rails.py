"""What an adversarial review of Gaps to answer found, each a way a gap's answer could be lost or a proposal could say more
than you did (#856, #857)."""
import json
import sys
import unittest.mock as mock
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import claude_code, cli, factsuggest, forms, gapchat, gaps, profile, prompts, reviewnotes, server, store
from test_fact_suggest import BESIDE, DONE, UNDONE
from test_gap_chat import FACT, SAID, Chat, reply
from test_gap_sizes import SECTION, Sized


class Kept(Sized):
    def notes_file(self, folder, *names):
        path = self.root / "applications" / folder
        path.mkdir(exist_ok=True)
        listed = "\n".join(f"{n}. **{name}.** {rest}" for n, (name, rest) in enumerate(names, 1))
        (path / "notes.md").write_text(f"# Hooli: Lead\n\n## Gaps to prepare for\n\n{listed}\n", encoding="utf-8")

    def sizes(self):
        return {g["id"]: g["size"] for g in gaps.view()["groups"]}

    def test_an_answer_about_one_gap_never_answers_or_removes_anothers(self):
        for folder, name in (("a", "Zig"), ("b", "Haskell"), ("c", "Zig and Haskell")):
            self.notes_file(f"2026-12-{folder}", (name, "x"))
        before = self.sizes()
        self.assertEqual((before["zig"], before["haskell"]), ("triage", "triage"))
        self.save({"id": "zig", "answer": "partial", "note": "Only a parser"})
        self.assertEqual((self.sizes()["zig"], self.sizes()["haskell"]), ("partial", "triage"))
        self.save({"id": "haskell", "answer": "dismissed", "note": "Nobody asked"})
        self.assertEqual((self.sizes()["zig"], self.sizes()["haskell"]), ("partial", "dismissed"))
        self.assertIn(("Zig", "Partial gap. Only a parser"), self.notes())
        gaps.forget("haskell")
        self.assertEqual((self.sizes()["zig"], self.sizes()["haskell"]), ("partial", "triage"))
        self.assertEqual(self.notes(), [("Zig", "Partial gap. Only a parser")])

    def test_a_gaps_own_answer_comes_before_any_other(self):
        def row(gap_id, answer, *words):
            return {"id": gap_id, "label": gap_id, "answer": answer, "at": "2026-12-01T10:00:00+00:00", "keys": [sorted(words)]}

        found = gaps.Group("team-size", "Team size", [gaps.Gap("a", 1, "Team size", "", "open", frozenset({"team", "size"}))])
        own, renamed = row("team-size", "no", "team", "size"), row("size-of-team", "yes", "team", "size", "hired")
        before = row("size-of-the-team", "partial", "team", "size")  # The same words, so it's the same gap under a name it had.
        budget = row("team-budget", "no", "team", "size", "budget")
        for rows, listed, wanted in (
                ([own, renamed], (), own), ([renamed, own], (), own),
                ([renamed], (), renamed), ([budget, renamed], (), renamed),
                # The newest match is another listed gap's, so an older yes isn't taken in its place.
                ([renamed, budget], ("team-budget",), None), ([budget, renamed], ("team-budget",), renamed),
                ([renamed, budget, own], ("team-budget",), own),
                ([before, budget], ("team-budget",), before), ([before, renamed], (), before)):
            with self.subTest(rows=[r["id"] for r in rows], listed=listed):
                self.assertEqual(gaps.answer_for(found, rows, [r for r in rows if r["id"] in ("team-size", *listed)]), wanted)

    def test_a_changed_mind_outlives_a_gaps_change_of_name(self):
        line = gaps._fact_lines(self.facts())[0]
        self.notes_file("2026-12-a", ("Kotlin", "x"))
        self.save({"id": "kotlin", "answer": "yes", "fact": line})
        for folder in "bc":
            self.notes_file(f"2026-12-{folder}", ("Kotlin Compose", "x"))
        self.assertEqual(self.sizes()["kotlin-compose"], "yes")
        self.save({"id": "kotlin-compose", "answer": "no"})
        for folder in "de":
            self.notes_file(f"2026-12-{folder}", ("Kotlin", "x"))
        self.assertEqual(self.sizes()["kotlin"], "no")

    def test_a_gap_keeps_its_answer_when_its_new_name_is_nearer_another_gap(self):
        for folder, name in (("a", "Kotlin"), ("b", "Compose layouts"), ("c", "Compose"), ("d", "Kotlin Compose")):
            self.notes_file(f"2026-12-{folder}", (name, "x"))
        self.save({"id": "kotlin", "answer": "partial", "note": "Only at home"})
        self.save({"id": next(gap_id for gap_id in self.sizes() if gap_id.startswith("compose")), "answer": "no"})
        for folder in "ef":
            self.notes_file(f"2026-12-{folder}", ("Kotlin Compose", "x"))
        self.assertEqual(self.sizes()["kotlin-compose"], "partial")

    def test_answering_two_gaps_that_became_one_leaves_nothing_of_the_other(self):
        self.notes_file("2026-12-b", ("Kotlin", "x"))
        self.notes_file("2026-12-c", ("Compose", "x"))
        self.save({"id": "kotlin", "answer": "partial", "note": "At home"}, {"id": "compose", "answer": "no", "text": "Compose layouts"})
        self.assertIn("Compose layouts", self.facts())
        for folder in "ade":
            self.notes_file(f"2026-12-{folder}", ("Kotlin Compose", "x"))
        found = gaps.view()
        match = gaps.find(found, "kotlin-compose")
        after = gaps.apply(self.facts(), found, match, gaps.reply({"id": "kotlin-compose", "answer": "dismissed"}, match))
        self.assertNotIn("Reviewed gap “Kotlin”", after)
        self.assertNotIn("Reviewed gap “Compose”", after)
        self.assertNotIn("Compose layouts", after)

    def test_an_answer_stays_with_its_gap_when_gaps_of_one_name_are_numbered_again(self):
        self.notes_file("2026-12-b", ("Domain", "Data center power."))
        self.notes_file("2026-12-c", ("Domain", "Consumer wearables."))
        self.save({"id": "domain", "answer": "partial", "note": "One"}, {"id": "domain-2", "answer": "dismissed", "note": "Two"})
        self.notes_file("2026-12-a", ("Domain", "Retail banking ledgers."))

        def sizes():
            return {word: g["size"] for g in gaps.view()["groups"] for word in ("power", "wearables", "banking") if word in g["members"][0]["text"]}

        self.assertEqual(sizes(), {"power": "partial", "wearables": "dismissed", "banking": "triage"})
        self.save({"id": "domain", "answer": "talk_past", "note": "Three"})
        self.assertEqual(sizes(), {"power": "partial", "wearables": "dismissed", "banking": "talk_past"})

    def test_two_gaps_with_one_name_are_told_apart_and_both_kept(self):
        self.notes_file("2026-12-a", ("Domain", "Data center power infrastructure."))
        self.notes_file("2026-12-b", ("Domain", "Consumer wearables."))
        found = {g["id"]: g["label"] for g in gaps.view()["groups"] if g["id"].startswith("domain")}
        self.assertEqual(sorted(found), ["domain", "domain-2"])
        self.assertEqual(len(set(found.values())), 2, found)
        self.assertTrue(all(label.startswith("Domain") for label in found.values()))
        self.save({"id": "domain", "answer": "partial", "note": "One"}, {"id": "domain-2", "answer": "dismissed", "note": "Two"})
        self.assertEqual((self.sizes()["domain"], self.sizes()["domain-2"]), ("partial", "dismissed"))
        self.assertEqual(len(self.notes()), 2)

    def test_a_complete_gap_goes_under_unsupported_by_its_plain_name(self):
        rest = "Data center power infrastructure, which the posting asks for by name and more than once."
        self.notes_file("2026-12-a", ("Domain", rest))
        self.notes_file("2026-12-b", ("Domain", "Consumer wearables."))
        label = self.group("domain")["label"]
        self.assertIn("…", label)  # Told apart in the list by what follows it, which is cut there.
        self.save({"id": "domain", "answer": "no"})
        self.assertIn("Domain", self.unsupported())
        self.assertNotIn("…", self.facts())
        self.assertEqual((self.sizes()["domain"], self.sizes()["domain-2"]), ("no", "triage"))

    def test_a_long_name_is_never_cut_inside_a_word(self):
        name = "Certified experience with " + "programmable logic controllers " * 4 + "in regulated pharmaceutical plants"
        self.notes_file("2026-12-a", (name, "Nothing on record."))
        found = next(g for g in gaps.view()["groups"] if g["name"] == name)
        self.assertLessEqual(len(found["label"]), 120)
        self.assertTrue(name.startswith(found["label"].removesuffix("…") + " "), found["label"])
        self.save({"id": found["id"], "answer": "no"})
        self.assertIn(name, self.unsupported())

    def test_one_word_longer_than_that_still_names_the_gap(self):
        name = "x/" * 80 + "y"
        self.notes_file("2026-12-a", (name, "Nothing on record."))
        label = next(g for g in gaps.view()["groups"] if g["name"] == name)["label"]
        self.assertEqual(label, f"{name[:119]}…")

    def test_the_first_sentence_of_the_newest_reason_is_given(self):
        for n, (rest, why) in enumerate((
                ("The posting asks for 3.5 years, e.g. CAN. Nothing on record.", "The posting asks for 3.5 years, e.g. CAN."),
                ("Nothing on record", "Nothing on record"), ("", ""), ("Is it needed? Ask first.", "Is it needed?"),
                ("Two years at Contoso. they asked twice. So prepare.", "Two years at Contoso. they asked twice."),
                ("Partial. You ran one bench of two. So prepare.", "Partial. You ran one bench of two."), ("Partial.", "Partial."),
                ("*Record silent* by name, __so__ a **real** gap in snake_case_names at 4*2*3.", "Record silent by name, so a real gap in snake_case_names at 4*2*3."))):
            with self.subTest(rest):
                self.notes_file(f"2026-12-{n}", (f"Zig{n}", rest))
                self.assertEqual(next(g for g in gaps.view()["groups"] if g["name"] == f"Zig{n}")["why"], why)
        self.notes_file("2026-12-y", ("Zig0", "An older reason. More."))
        self.notes_file("2026-12-z", ("Zig0", "A newer reason. More."))
        self.assertEqual(next(g for g in gaps.view()["groups"] if g["name"] == "Zig0")["why"], "A newer reason.")

    def test_a_name_too_long_to_type_is_still_kept_whole(self):
        name = "Experience with " + "programmable logic controllers " * 12 + "in plants"
        self.notes_file("2026-12-a", (name, "Nothing on record."))
        gap_id = next(g["id"] for g in gaps.view()["groups"] if g["name"] == name)
        for given in ({}, {"text": name}):  # As the terminal and the page send it.
            with self.subTest(given=bool(given)):
                self.assertIn(f"- {name}\n", support.lf(self.draft({"id": gap_id, "answer": "no", **given}), "facts"))

    def test_an_answer_kept_under_a_name_that_was_cut_still_counts(self):
        name = "Certified experience with programmable logic controllers and safety relays on lines that fill and pack regulated pharmaceutical goods"
        self.notes_file("2026-12-a", (name, "Nothing on record."))
        found = next(g for g in gaps.view()["groups"] if g["name"] == name)
        cut = name[:120]  # As it was named before, "pharmac" and all.
        self.assertNotEqual(name[120], " ")
        gaps._save_answers([{"id": found["id"], "label": cut, "answer": "partial", "at": store.now(), "lines": [],
                             "keys": [sorted(gaps.tokens(cut))], "reason": "One line of three"}])
        path = self.root / "profile" / "facts.md"
        path.write_text(reviewnotes.with_gap_note(self.facts(), cut, "Partial gap. One line of three"), encoding="utf-8")
        self.assertEqual(self.sizes()[found["id"]], "partial")
        # Under another id too, by the words it was kept under.
        gaps._save_answers([{**gaps.answers()[0], "id": "another-name"}])
        self.assertEqual(self.sizes()[found["id"]], "partial")
        self.save({"id": found["id"], "answer": "talk_past", "note": "Two of three"})
        self.assertEqual([said for _, said in self.notes()], ["Can talk past. Two of three"])
        self.assertEqual(len(gaps.answers()), 1)

    def test_a_name_with_a_comment_mark_is_refused_as_typed_words_are(self):
        self.notes_file("2026-12-a", ("Forklifts <!-- and cranes", "x"))
        gap_id = next(g["id"] for g in gaps.view()["groups"] if g["name"].startswith("Forklifts"))
        with self.assertRaisesRegex(ValueError, "<!--"):
            self.draft({"id": gap_id, "answer": "no"})

    def test_a_save_that_couldnt_keep_an_answer_is_refused_whole(self):
        answers = [{"id": "rust", "answer": "dismissed", "note": "Not needed"}, {"id": "team-size", "answer": "partial"}]
        result, versions, before = self.draft(*answers), profile.versions(), self.facts()
        body = {"changes": result["changes"], "based_on": versions, "step": "gaps", "reason": "Gaps to answer"}
        # A daily run writes notes that name the gap otherwise while the page is open.
        for name in ("a", "b", "c"):
            self.notes_file(f"2026-12-{name}", ("Systems Rust", "x"))
        self.assertNotIn("rust", self.sizes())
        with self.assertRaisesRegex(ValueError, "nothing was saved"):
            server._save_profile({**body, "answers": answers})
        self.assertEqual((self.facts(), gaps.answers()), (before, []))
        # Nor one whose words aren't in the files it's saved with.
        with self.assertRaisesRegex(ValueError, "“Team size”"):
            server._save_profile({**body, "answers": [{"id": "team-size", "answer": "no"}]})
        self.assertEqual((self.facts(), gaps.answers()), (before, []))

    def test_a_line_two_complete_gaps_share_goes_with_the_last(self):
        words = "Anything on a ship"
        self.save({"id": "rust", "answer": "no", "text": words}, {"id": "team-size", "answer": "no", "text": words})
        result = self.draft({"id": "rust", "answer": "partial"})
        self.assertIn(f"- {words}", result["changes"]["facts"])

    def test_a_comment_mark_cant_be_put_in_a_fact_or_a_section(self):
        for raw in ({"text": "Wrote a CAN driver <!--", "section": SECTION}, {"text": "Wrote --> it", "section": SECTION},
                    {"text": "Wrote a CAN driver", "section": "Rust <!-- and more"}):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "<!--"):
                self.draft({"id": "rust", "answer": "yes", **raw})
        with self.assertRaisesRegex(ValueError, "<!--"):
            factsuggest.add(self.facts(), [{"text": "Wrote a CAN driver <!--", "section": SECTION}])
        self.assertEqual(forms.outside_comments("A fact -- with dashes", "A fact"), "A fact -- with dashes")

    def test_the_drafter_uses_the_line_a_note_names_only_while_its_a_fact(self):
        text = prompts.template("tailor.md")
        self.assertRegex(text, r"\*Closed\*: .*only while it's still a fact")


class Rework(Sized):
    def said(self):
        jobs = [dict(row) for row in self.conn.execute("SELECT * FROM jobs")]
        return gaps.rework(self.conn, jobs, self.root).get(self.globex, "")

    def test_only_what_you_answer_last_about_a_gap_is_said(self):
        self.save({"id": "rust", "answer": "partial"}, {"id": "travel", "answer": "dismissed", "note": "A choice"})
        self.save({"id": "rust", "answer": "talk_past"})
        said = self.said()
        self.assertEqual(said.count("“Rust”"), 1)
        self.assertIn("“Can talk past” now", said)
        self.assertIn("you marked it N/A: A choice", said)

    def test_a_gap_back_in_triage_is_no_reason_to_rework(self):
        self.save({"id": "rust", "answer": "partial"}, {"id": "team-size", "answer": "partial"})
        gaps.forget("rust", self.conn)
        self.assertNotIn("Rust", self.said())
        self.assertIn("Team size", self.said())
        server._gap_question({"action": "forget", "id": "team-size"})
        self.assertEqual(self.said(), "")
        self.save({"id": "rust", "answer": "no"})
        self.assertIn("Rust", self.said())

    def test_a_save_that_flags_no_draft_doesnt_say_it_will(self):
        flagged = "flagged on the to-do list"
        self.assertNotIn(flagged, " ".join(self.draft({"id": "travel", "answer": "dismissed"})["notes"]))
        for answer in ({"id": "travel", "answer": "dismissed", "note": "A choice"}, {"id": "travel", "answer": "partial"}):
            self.assertIn(flagged, " ".join(self.draft(answer)["notes"]))

    def test_words_that_are_too_long_say_which_gap(self):
        for part in ("text", "note"):
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, "“Rust”.*over 300"):
                self.draft({"id": "rust", "answer": "partial", "section": SECTION, part: "x" * 301})


class Rails(Chat):
    def one(self, proposal, *said):
        found = self.say(reply(proposal), *said)
        self.assertEqual(len(found["proposals"]), 1, found)
        return found["proposals"][0]

    def test_a_fact_joined_from_two_things_you_said_is_marked(self):
        cases = (("We had 40 warehouse robots on the floor. I tested 3 of them.", "Tested 40 warehouse robots", ["40 warehouse robots", "I tested 3"]),
                 ("We had 40 warehouse robots on the floor. I tested 3 of them.", "Tested 40 warehouse robots",
                  ["We had 40 warehouse robots on the floor. I tested 3"]),
                 ("I led the coffee club. My company has 12 engineers building robots.", "Led 12 engineers building robots",
                  ["I led the coffee club", "12 engineers building robots"]))
        for said, text, quotes in cases:
            with self.subTest(text=text, quotes=quotes):
                self.assertIn("no one thing", self.one({**FACT, "text": text, "quotes": quotes}, said)["warning"])
        self.assertEqual(self.one(FACT, SAID)["warning"], "")

    def test_a_fact_you_took_back_is_marked(self):
        back = "Sorry, I mixed that up. I never wrote a CAN driver in Rust for our test bench, Sam did."
        for said in ((SAID, back), (back, SAID)):
            with self.subTest(first=said[0][:20]):
                self.assertIn("Check this one", self.one(FACT, *said)["warning"])

    def test_a_fact_about_people_you_were_only_next_to_is_marked(self):
        for said, text in BESIDE:
            with self.subTest(said=said):
                self.assertEqual(self.judged([said], text), "marked")

    def test_a_wish_a_plan_or_a_denial_never_becomes_a_fact(self):
        for said, text in UNDONE:
            with self.subTest(said=said):
                found = self.say(reply({**FACT, "text": text, "quotes": [said]}), said)
                self.assertEqual((found["proposals"], [row["why"] for row in found["left_out"]]), ([], [gapchat.NOT_DONE]))

    def test_nor_when_the_agent_quotes_only_the_part_that_sounds_done(self):
        said = "I wish I had run a Kubernetes cluster."
        for before, quotes in (((), ["run a Kubernetes cluster"]), (("We talked about a Kubernetes cluster.",), ["a Kubernetes cluster"]),
                               (("They have a Kubernetes cluster.",), ["have a Kubernetes cluster", "run a Kubernetes cluster"])):
            with self.subTest(quotes=quotes):
                self.assertEqual(self.say(reply({**FACT, "text": "Ran a Kubernetes cluster", "quotes": quotes}), *before, said)["proposals"], [])

    def judged(self, said, text, quotes=None):
        """What the chat makes of a fact proposed from your messages: "left out", "marked" or "plain"."""
        groups = [{"id": "rust", "label": "A gap", "members": [{"text": "A gap"}]}]
        proposal = {"gap": "rust", "size": "yes", "text": text, "quotes": quotes or [max(said, key=len)]}
        found = gapchat.vet(reply(proposal), said, groups, "")
        if found["proposals"]:
            return "marked" if found["proposals"][0]["warning"] else "plain"
        return "left out" if found["left_out"][0]["why"] == gapchat.NOT_DONE else "no fact"

    @staticmethod
    def said(name):
        """Each message or messages of a table of wordings, with the fact proposed from them."""
        for line in (Path(__file__).parent / "fixtures" / "said" / name).read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                said, text = line.rsplit("|", 1)
                yield [message.replace("\\n", "\n").strip() for message in said.split("||")], text.strip()

    def test_only_what_you_plainly_say_you_did_goes_unmarked(self):
        unmarked = [(said, text) for said, text in self.said("undone.txt") if self.judged(said, text) == "plain"]
        self.assertEqual(unmarked, [])

    def test_what_you_say_you_did_is_never_refused_as_a_wish(self):
        found = {(*said, text): self.judged(said, text) for said, text in self.said("done.txt")}
        self.assertEqual([case for case, how in found.items() if how == "left out"], [])
        # Marking everything would hold too, and then a mark would say nothing.
        self.assertGreater(sum(how == "plain" for how in found.values()), len(found) * 0.4)

    def test_what_stands_beside_a_sentence_is_read_with_it(self):
        budget = "Managed a budget"
        cases = (  # Your messages, and whether the fact may go unmarked.
            (["Things I've never done:\n- managed a budget\n- hired people"], False), (["To do:\n- Managed a budget"], False),
            (["Managed a budget?\nNo"], False), (["I managed a budget. No I didn't."], False), (["I managed a budget. Just kidding."], False),
            (["- Managed a budget\n- Hired people\n\nNone of these"], False), (["I managed a budget.", "sorry I lied, I never did"], False),
            (["I managed a budget.", "No wait, that's not right, I just tracked it."], False),
            (["I wish I had led a team; managed a budget"], False), (["I'd love to say yes, I managed a budget"], False),
            (["What I did there:\n- managed a budget\n- hired people"], True), (["Have I? Yes. I managed a budget."], True),
            (["I managed a budget.", "No, never touched Rust."], True), (["I managed a budget. No one else did."], True))
        for said, plain in cases:
            with self.subTest(said=said):
                self.assertEqual(self.judged(said, budget, ["managed a budget"]) == "plain", plain)

    def test_a_thing_you_did_is_still_proposed_beside_a_wish(self):
        for said, text in DONE:
            with self.subTest(said=said):
                self.assertIn(self.judged([said], text), ("plain", "marked"))
        # A wish in one message, and what you did about it in the next.
        did = "I ran a Kubernetes cluster at home last year."
        self.assertEqual(self.one({**FACT, "text": "Ran a Kubernetes cluster at home", "quotes": [did]},
                                  "I'd love to run a Kubernetes cluster at work.", did)["warning"], "")

    def test_saying_it_again_after_a_wish_is_enough(self):
        wish = "I wish I had run a Kubernetes cluster at work."
        for text in ("Ran a Kubernetes cluster at home", "Ran a Kubernetes cluster"):
            with self.subTest(text=text):
                self.assertEqual(self.judged([wish, "I ran one at home."], text, ["Kubernetes cluster", "I ran one at home"]), "marked")
        grafana = "I built a dashboard in Grafana. It was for 12 engineers."
        for more in ("I'd like to build another dashboard in Grafana.", "I've never built a dashboard in Datadog."):
            with self.subTest(more=more):
                self.assertEqual(self.judged([grafana, more], "Built a Grafana dashboard for 12 engineers", [grafana]), "marked")

    def test_a_new_section_says_no_more_than_you_did(self):
        for title, kept in (("Led 40 engineers at NASA on Kubernetes", ""), ("Kubernetes", ""), ("Rust drivers", "Rust drivers"),
                            ("robotics AND firmware", "Robotics and firmware"), ("Leadership", "Leadership"), ("12 years of Rust", "")):
            with self.subTest(title=title):
                self.assertEqual(self.one({**FACT, "section": title}, SAID)["section"], kept)

    def test_import_holds_a_new_section_to_the_document(self):
        source = "I wrote a CAN driver in Rust for our test bench."
        for title, kept in (("At NASA on Kubernetes", ""), ("Rust drivers", "Rust drivers"), ("Leadership", "Leadership")):
            answer = json.dumps({"facts": [{"text": "Wrote a CAN driver in Rust", "quote": source, "section": title}]})
            with self.subTest(title=title):
                self.assertEqual(factsuggest.vet(answer, source, self.facts())["suggestions"][0]["section"], kept)

    def test_a_note_that_says_what_you_didnt_is_marked(self):
        found = self.one({**FACT, "note": "They shipped Rust to 5,000 customers at NASA"}, SAID)
        self.assertIn("note", found["warning"])
        self.assertEqual(self.one({**FACT, "note": "Nothing in Rust has shipped"}, SAID)["warning"], "")

    def test_a_scrap_of_a_word_doesnt_make_a_gap_complete(self):
        for quote, holds in (("it", False), ("a", False), ("never touched it", True)):
            for size in ("no", "dismissed"):
                with self.subTest(quote=quote, size=size):
                    found = self.say(reply({"gap": "rust", "size": size, "quotes": [quote]}), "Honestly I never touched it in a job")
                    self.assertEqual(len(found["proposals"]), int(holds))
        self.assertEqual(len(self.say(reply({"gap": "rust", "size": "no", "quotes": ["Nope"]}), "Nope, not once.")["proposals"]), 1)

    def test_an_id_it_gives_a_fact_is_dropped(self):
        self.assertEqual(self.one({**FACT, "text": f"{FACT['text']} {{#hired-4}}"}, SAID)["text"], FACT["text"])
        self.assertEqual(self.say(reply({**FACT, "text": "Wrote a CAN driver <!--"}), SAID)["proposals"], [])

    def test_an_answer_nested_too_deep_is_refused(self):
        with self.assertRaisesRegex(ValueError, "couldn't be read"):
            self.say('{"message": ' + "[" * 200_000, SAID)

    def test_an_empty_answer_isnt_read_as_something_said(self):
        empty = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": ""})
        self.assertEqual(claude_code._read_result(empty)[0], "")
        self.assertEqual(claude_code._read_result(empty.replace('"success"', '"error_max_turns"'))[0], "error_max_turns")

    def test_a_gap_that_went_away_meanwhile_doesnt_stop_the_chat(self):
        self.assertEqual(len(self.say(reply(FACT), SAID, ids=("rust", "gone"))["proposals"]), 1)
        with self.assertRaisesRegex(ValueError, "[Ss]tart a new chat"):
            self.say(reply(), SAID, ids=("gone",))


class Terminal(Sized):
    def run_cli(self, *args):
        out: list[str] = []
        with mock.patch.object(sys, "argv", ["pyrite", "gaps", *args]), mock.patch("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a)))):
            try:
                cli.main()
            except SystemExit as stop:
                out.append(str(stop.code or ""))
        return "\n".join(out)

    def test_a_fact_only_goes_with_a_size_that_takes_one(self):
        before = self.facts()
        for flags in (("--no",), ("--na",), ("--yes", "Wrote it")):
            with self.subTest(flags=flags):
                self.assertIn("--fact", self.run_cli("answer", "rust", *flags, "--fact", "Wrote a CAN driver", "--section", SECTION))
        self.assertEqual((self.facts(), gaps.answers()), (before, []))

    def test_forget_says_where_the_gap_is_now(self):
        self.save({"id": "rust", "answer": "no", "text": "Rust in production"}, {"id": "team-size", "answer": "partial"})
        self.assertNotIn("back in triage", self.run_cli("forget", "rust"))
        self.assertIn("back in triage", self.run_cli("forget", "team-size"))
