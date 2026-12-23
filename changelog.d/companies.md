### Added

- **Companies**, a new view, lists the companies interested in you and the ones you're interested in. Pick one to see what's new there, what's in play and every application you've sent it, with passed and expired postings folded away. Search it, sort it, or keep only companies you've applied to a number of times ([Companies](docs/dashboard.md#companies)).
- **Rejected, but encouraged** closes a job as **Rejected** does and logs that the company asked you to keep applying. You can log a sign like that at any time, on a job's panel or on the company's page: a recruiter who got in touch, a job they suggested, a referral.
- **I'm interested in this company**, a tick on every job's panel. Without it, two applications to a company count as interest.
- Openings at a company interested in you, or that you ticked, gain 10 in Priority: `interest_points` under `[freshness]`. One that's interested in you no longer loses points for having turned you down, and your limit on applications to one company doesn't warn you there.
