### Changed

- A prospect your filters stop taking is kept, not deleted. A rescore leaves it out with the reason, under **Closed** as **Left out by your filters**, and it comes back by itself once your filters take it again. **Undo pass**, or any status you set, keeps it for good. A new listing of one is judged by its own place (#815).
- `pyrite rescore` copies the database first, as **Rescore now** does. It and `pyrite discover` refuse while any run is going, name it, and show as runs themselves. A board check copies the database before every rescore of its own (#815).

### Fixed

- A posting stored without its text, as remote SmartRecruiters roles that name an office were, gets it at a later board check, 25 a day at most, and is scored with it. Two postings with no text are no longer taken for one job (#750).
