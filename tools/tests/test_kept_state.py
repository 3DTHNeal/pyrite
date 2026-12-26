"""The copy of the state a browser keeps, which the page draws while the first answer is on its way (#818)."""
import unittest

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from test_job_panel import node

OLD = '{"at":"2026-10-01T08:00:00Z","state":{"jobs":["from weeks ago"]}}'


class KeptState(unittest.TestCase):
    def after(self, room: int, removes: bool = True) -> str | None:
        """What the browser holds once a newer state is kept, starting from an older copy, with room for so many
        characters. A browser with storage turned off refuses to remove one too."""
        return node(["LAST_STATE", "lastState", "dropKept", "packJobs", "keepState"], f"""(() => {{
          globalThis.document = {{ documentElement: {{ dataset: {{ workspace: "ours" }} }} }};
          const held = {{ [lastState()]: {OLD!r} }};
          globalThis.state = {{ jobs: [{{ company: "from today" }}] }};
          globalThis.localStorage = {{
            get length() {{ return Object.keys(held).length; }}, key: (at) => Object.keys(held)[at],
            setItem(key, text) {{ if (text.length > {room}) throw new Error("QuotaExceededError"); held[key] = text; }},
            removeItem(key) {{ if (!{str(removes).lower()}) throw new Error("SecurityError"); delete held[key]; }},
          }};
          keepState();
          return held[lastState()] ?? null;
        }})()""")

    def test_a_state_that_fits_is_kept(self):
        self.assertIn("from today", self.after(room=5_000_000) or "")

    def test_one_too_large_to_keep_leaves_no_older_copy_behind(self):
        self.assertIsNone(self.after(room=10))

    def test_storage_that_refuses_everything_stops_nothing(self):
        self.assertEqual(self.after(room=10, removes=False), OLD)


if __name__ == "__main__":
    unittest.main()
