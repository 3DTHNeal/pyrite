### 2026-12-24 A test that reached the network and passed anyway

- **Symptom:** tests of the to-do list asked the BEA for its price lists. They passed, since the code takes a failed download in its stride, and only took longer (#900).
- **Cause:** one download was stood in for in the shared test setup, and the two like it weren't.
- **Rule:** proposed: a test run refuses every address outside the machine and fails on a try, rather than trusting each test to stand in for its downloads.

### 2026-12-24 A merge that broke a test neither branch ran

- **Symptom:** `gaps.apply()` gained an argument on one branch, while another added `realistic.py`, which calls it the old way. Both were merged, and every test over the invented search failed from then on.
- **Cause:** each branch ran the modules it had touched, and the call sits in a helper. mypy doesn't read the tests.
- **Rule:** proposed: after merging branches written side by side, run every test before anything branches from the result.
