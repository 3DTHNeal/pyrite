"""A closed job that was never sent is a short row in the page's state, since the jobs are never thinned: nothing reads
its text but the pay comparison, and it changes nothing the page says of the others (#801)."""
import json
import unittest
from pathlib import Path
from unittest import mock

import support

import test_announce
from pyrite import pagestate, score, server, signals, store
from test_job_panel import node

CFG = support.CFG
# What a browser holds for one site, in characters.
ROOM = 5_000_000
TEXT = ("Bring up boards, write drivers and own the release. " * 60) + "Pay: ${low},000 - ${high},000 per year. Apply by {day}."


def fill(base, count=3):
    """A workspace with some of everything: prospects, drafts, applications, and closed jobs sent and not, which paid best."""
    at, day = store.now(), "June 30, 2031"
    reasons = json.dumps([f"One reason of several it scores what it does, {n} +{n}" for n in range(12)])
    for n in range(count):
        for status, more in (("new", {}), ("shortlisted", {}), ("ready", {"ready_at": at}), ("applied", {"applied_at": at}),
                             ("interviewing", {"applied_at": at, "interview_at": at}), ("rejected", {"applied_at": at}),
                             ("passed", {"fit_reason": "Too far from what you want."}), ("closed", {"ready_at": at}), ("rejected", {})):
            pays = 80 if status in ("new", "shortlisted", "ready") else 200
            base.add(source_id=f"{status}-{n}-{bool(more.get('applied_at'))}", source_key="greenhouse:brightwater",
                     company=f"Brightwater Motion {n % 2}", title=f"Embedded Engineer {n}", status=status, track="Embedded",
                     location="Madison, WI", location_kind="local", closed_out_at=at if status in ("rejected", "passed", "closed") else None,
                     score_reasons=reasons, description=TEXT.format(low=pays, high=pays + 30 + n, day=day), **more)
    base.conn.commit()


def jobs(state):
    return {job["id"]: job for job in state["jobs"]}


class ShortRows(support.Base):
    def whole(self):
        """The state with every row in full, as it was before closed ones were short."""
        with mock.patch.object(pagestate, "_is_short", return_value=False):
            return server.build_state(self.conn, CFG)

    def test_only_a_closed_job_never_sent_is_short_and_a_short_row_is_small(self):
        fill(self)
        rows = jobs(server.build_state(self.conn, CFG)).values()
        self.assertEqual({(j["status"], bool(j["applied_at"])) for j in rows if j.get("short")},
                         {("passed", False), ("closed", False), ("rejected", False)})
        self.assertEqual({(j["status"], bool(j["applied_at"])) for j in rows if not j.get("short")},
                         {("new", False), ("shortlisted", False), ("ready", False), ("applied", True), ("interviewing", True), ("rejected", True)})
        for job in rows:
            if job.get("short"):
                with self.subTest(job["status"]):
                    self.assertLess(len(json.dumps(job)), 700)

    def test_its_text_is_read_for_pay_and_nothing_else(self):
        fill(self)
        short = sum(bool(j.get("short")) for j in server.build_state(self.conn, CFG)["jobs"])
        everything = self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        self.assertGreater(short, 0)
        signals._find_comp.cache_clear()
        self.addCleanup(signals._find_comp.cache_clear)
        with mock.patch.object(pagestate, "_enrich", wraps=pagestate._enrich) as full, \
                mock.patch.object(score, "freshness", wraps=score.freshness) as fresh, \
                mock.patch.object(signals, "read", wraps=signals.read) as read, \
                mock.patch.object(signals, "comp_for", wraps=signals.comp_for) as pay:
            server.build_state(self.conn, CFG)
        self.assertEqual([full.call_count, fresh.call_count, read.call_count], [everything - short] * 3)
        # Once for every job to compare by, and once more for each that's judged.
        self.assertEqual(pay.call_count, everything + everything - short)

    def test_nothing_else_the_page_is_told_changes(self):
        fill(self, 7)
        new, was = server.build_state(self.conn, CFG), self.whole()
        self.assertFalse(any(job.get("short") for job in was["jobs"]))
        self.assertEqual([j["id"] for j in new["jobs"]], [j["id"] for j in was["jobs"]])
        self.assertTrue(any(j.get("pay_reasons") for j in new["jobs"]))  # Pay is compared, with the closed ones among its peers.
        before = jobs(was)
        for job in new["jobs"]:
            whole = before[job["id"]]
            if not job.get("short"):
                self.assertEqual(job, whole)
            else:
                shown = {key: value for key, value in job.items() if key not in ("short", "closing_note")}
                self.assertEqual(shown, {key: whole[key] for key in shown})
                self.assertEqual(job["closing_note"], whole["closing_note"] or (whole["fit_reason"] if job["status"] == "passed" else ""))
        for part in was:
            if part != "jobs":
                with self.subTest(part):
                    if part == "health":  # When each was checked, a second apart on a slow computer.
                        for state in (new, was):
                            self.assertTrue(state[part].pop("checked_at"))
                    self.assertEqual(new[part], was[part])

    def test_one_with_mail_that_may_be_its_reply_is_whole_and_on_the_list(self):
        job = self.add(source_id="heard", company="Brightwater Motion", title="Embedded Engineer", status="passed")
        store.log_event(self.conn, job, store.REPLY_DETECTED, "Your application")
        state = server.build_state(self.conn, CFG)
        self.assertNotIn("short", jobs(state)[job])
        self.assertEqual([o["job_id"] for o in state["orders"] if o["kind"] == "Possible reply"], [job])

    def test_a_run_still_going_on_one_is_told(self):
        job = self.add(source_id="going", status="passed")
        run = {"state": "running", "at": store.now(), "detail": ""}
        with mock.patch.object(server.refresh, "states", return_value={job: run}):
            row = jobs(server.build_state(self.conn, CFG))[job]
        self.assertEqual((row["short"], row["refresh"]), (True, run))

    def test_one_with_an_interview_round_is_whole(self):
        self.add(source_id="round", status="withdrawn", interview_at=store.now())
        self.assertNotIn("short", server.build_state(self.conn, CFG)["jobs"][0])


class KeptCopy(support.Base):
    def test_three_thousand_jobs_fit_and_come_back_as_they_were(self):
        fill(self)
        state = json.loads(json.dumps(server.build_state(self.conn, CFG), default=str))
        kinds = [[j for j in state["jobs"] if j.get("short")], [j for j in state["jobs"] if j["status"] in ("new", "ready")],
                 [j for j in state["jobs"] if j["applied_at"]]]
        many = [{**rows[n % len(rows)], "id": 10_000 * at + n} for at, (rows, count) in enumerate(zip(kinds, (2000, 800, 200), strict=True))
                for n in range(count)]
        state["jobs"] = many
        self.assertGreater(len(json.dumps(state)), ROOM)  # As it comes, it's too large to keep.
        size, same = node(["LAST_STATE", "lastState", "dropKept", "packJobs", "unpackJobs", "keepState", "keptState"], f"""(() => {{
          globalThis.document = {{ documentElement: {{ dataset: {{ workspace: "ours" }} }} }};
          const held = {{}};
          globalThis.state = JSON.parse(require("fs").readFileSync({self.written(state)!r}, "utf8"));
          globalThis.localStorage = {{ length: 0, getItem: (key) => held[key] ?? null, removeItem(key) {{ delete held[key]; }},
            setItem(key, text) {{ if (text.length > {ROOM}) throw new Error("QuotaExceededError"); held[key] = text; }} }};
          keepState();
          const back = keptState();
          return [(held[lastState()] || "").length, Boolean(back) && require("util").isDeepStrictEqual(back.state, state)];
        }})()""")
        self.assertTrue(same)
        self.assertTrue(0 < size < ROOM * 0.8, size)

    def written(self, state):
        path = Path(self.tmp.name) / "state.json"
        path.write_text(json.dumps(state), encoding="utf-8")
        return str(path)

    def test_a_copy_an_older_pyrite_kept_still_reads(self):
        self.assertEqual(node(["LAST_STATE", "lastState", "packJobs", "unpackJobs", "keptState"], """(() => {
          globalThis.document = { documentElement: { dataset: { workspace: "ours" } } };
          globalThis.localStorage = { getItem: () => JSON.stringify({ at: "2026-10-01", state: { jobs: [{ id: 1 }] } }) };
          return keptState().state.jobs;
        })()"""), [{"id": 1}])


class OnThePage(test_announce.InTheBrowser):
    def test_closed_go_to_and_companies_list_it_and_undo_puts_it_back_at_once(self):
        self.add(source_id="gone", company="Brightwater Motion", title="Embedded Engineer", status="passed", fit_reason="Too far away.",
                 closed_out_at=store.now())
        self.add(source_id="open", company="Brightwater Motion", title="Controls Engineer", status="new")
        self.conn.commit()

        def look(page):
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.wait_for_selector("#archive tbody tr[data-id]", state="attached")
            page.wait_for_function("!keptAt && state")
            found = {"closed": page.inner_text("#archive tbody") or page.text_content("#archive tbody")}
            found["go to"] = page.evaluate("paletteMatch(paletteEntries(), 'embedded passed').map((e) => e.label)")
            found["company"] = page.evaluate("(() => { const c = state.companies[0]; companyOpened.add(`${c.key}|gone`); renderCompany(c); return $('company-page').textContent; })()")
            # Passed here, then the state that has it short comes, then Undo: back among the prospects at once, whole.
            found["undo"] = page.evaluate("""async () => {
              const id = state.jobs.find((j) => j.status === "new").id;
              const whole = structuredClone(state.jobs.find((j) => j.id === id));
              await jobAction(id, { action: "status", status: "passed" });
              await refresh();
              const short = state.jobs.find((j) => j.id === id).short;
              moveNow(id, "new");
              const now = state.jobs.find((j) => j.id === id);
              return [short, now.short, now.status, now.rank === whole.rank, Boolean(document.querySelector(`#radar tr[data-id="${id}"]`))];
            }""")
            # One closed before the page loaded has nothing to put back, so it waits for the state rather than draw half.
            found["waits"] = page.evaluate("""() => {
              const job = state.jobs.find((j) => j.title === "Embedded Engineer");
              moveNow(job.id, "new");
              return job.status;
            }""")
            return found, errors
        found, errors = self.browse(look, "#archive")
        self.assertEqual(errors, [])
        self.assertIn("Too far away.", found["closed"])
        self.assertEqual(found["go to"], ["Brightwater Motion: Embedded Engineer"])
        self.assertIn("Too far away.", found["company"])
        self.assertEqual(found["undo"], [True, None, "new", True, True])
        self.assertEqual(found["waits"], "passed")

    def test_an_open_panel_on_one_is_drawn_again_only_when_its_job_moves(self):
        # Its panel has the assay's verdict on its draft and its short row hasn't, which isn't a change to draw.
        job = self.add(source_id="gone", check_result=json.dumps({"ok": True, "errors": [], "warnings": [], "checked_at": store.now()}))
        store.set_status(self.conn, job, "passed")
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#archive tbody tr[data-id]", state="attached")
            return page.evaluate("""async (id) => {
              await refresh();
              await openJob(id);
              const drawn = [Boolean(panelDrawn.verdict)];
              const real = redrawKeeping;
              let times = 0;
              redrawKeeping = async () => { times += 1; };
              await look();
              drawn.push(times);
              await api(`/api/job/${id}/action`, { action: "unpass" });
              await look();
              redrawKeeping = real;
              return [...drawn, times];
            }""", job)
        self.assertEqual(self.browse(look, "#archive"), [True, 0, 1])


if __name__ == "__main__":
    unittest.main()
