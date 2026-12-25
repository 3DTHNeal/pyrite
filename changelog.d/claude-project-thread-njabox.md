### Added

- **Posting is gone**, beside **Open posting** on a job you haven't sent, closes it when its link is dead, without counting as a pass. It keeps its draft, and comes back if the posting does.
- A board check asks the link of every job you haven't sent, and closes the ones whose site says the page is gone. A site that's down, blocks Pyrite or asks for a sign-in closes nothing, a job listed somewhere else that's still up follows that listing, and an application you've sent is never closed for it.
- **Draft closed** on To do names a draft ready to send that a board check closed because its posting is gone, for three days. The check's own summary names it too.

### Changed

- A draft ready to send moves to Closed when its posting comes down, as any other job you haven't sent does. It used to stay in Ready to send, where it couldn't be sent.

### Fixed

- A Workday posting that was taken down was never seen to be gone, since Workday answers those as if they were private. Its job closes, and an application you sent for one shows **Posting down**.
- **Undo** of a **Reopen** no longer keeps a job closed for good when its posting is still up.
- A job listed on two boards could close after you stopped watching one of them, when the other had dropped it in an earlier check that took more than a second.
