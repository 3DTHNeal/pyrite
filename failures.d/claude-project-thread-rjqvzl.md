### 2026-12-26 The tests sent real alerts to the screen

- **Symptom:** on a Windows computer where the suite had run, 89 notifications were waiting, those that could be read all saying that a run or a check had failed. None had. With a stand-in for `notify-send` that kept a list, one full run sent 39.
- **Cause:** a test that makes a run fail reaches the health alert, which is on by default, and nothing between it and the system's own notifier. Test by test, only the ones about notifications replaced it.
- **Rule:** proposed: whatever the code can do outside its workspace (the network, the screen, a scheduler) is refused for the whole suite in `support.py`, and in what the tests start, not in each test that remembers to.
