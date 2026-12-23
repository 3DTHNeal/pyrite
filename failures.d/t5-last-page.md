### 2026-12-23 A second page test that passed only in this computer's font

- **Symptom:** `test_draft_marks.WholeReason.test_a_wide_window_shows_it_all_with_nothing_to_press` failed in CI's browser cell at 900 px, and passed elsewhere.
- **Cause:** only a reason that says a draft's place was shown whole. The first draft's was still cut to two lines with nothing to open it, and in DejaVu Sans, CI's only font, it takes three.
- **Rule:** the one proposed in `t3-ci.md` on December 22, that a test of what fits stretches the text. It repeated before the rule was taken up, so the Pre-review sweep should name a wide font beside the narrow window.
