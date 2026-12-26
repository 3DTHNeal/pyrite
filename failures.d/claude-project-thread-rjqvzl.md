### 2026-12-26 The tests sent real alerts to the screen

- **Symptom:** on a Windows computer where the suite had run, 89 notifications were waiting, those that could be read all saying that a run or a check had failed. None had. With a stand-in for `notify-send` that kept a list, one full run sent 39.
- **Cause:** a test that makes a run fail reaches the health alert, which is on by default, and nothing between it and the system's own notifier. Test by test, only the ones about notifications replaced it.
- **Rule:** proposed: whatever the code can do outside its workspace (the network, the screen, a scheduler) is refused for the whole suite in `support.py`, and in what the tests start, not in each test that remembers to.

### 2026-12-26 A test pressed the button of the section it had left

- **Symptom:** `test_first_run.FirstRun.test_setup_moves_on_to_the_next_section_a_draft_needs` failed on CI's Linux cell with Python 3.14, and again by itself, on a change that touches none of it. With `PYRITE_TEST_SLOW_ANSWERS=0.3` it failed every time, on main too.
- **Cause:** the address names the next section as soon as Continue is pressed, and the section is drawn once the server answers. The test waited for the address alone, so on a slow machine it pressed the old section's button, which leads where the page already was.
- **Rule:** after a press that moves on, wait for what the next step uses to be drawn, not for the address. Run a page test with slow answers before trusting it.

### 2026-12-26 No answer in time read as another program

- **Symptom:** `test_setup.TwoWorkspaces.test_pyrite_open_lands_on_the_workspace_named_last` failed once on CI's Windows cell with Python 3.14, and passed by itself: the test's own dashboard "wasn't started in a way Pyrite can stop".
- **Cause:** not proven, but the only way there with the dashboard answering: asking Windows for a process's command line through PowerShell gave nothing, as it does past its 15 seconds, and nothing was taken to mean another program.
- **Rule:** a wait that only stops something hanging is 30 seconds or more, in the program as in a test.
