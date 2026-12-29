### 2026-12-29 One constant given two values in a long file

- **Symptom:** letters began to warn about the state the job is in, seen by checking the same drafts before and after. `_AT_A_PLACE` was given again 5,400 lines below its first use. `_OF_THEM` had gone the same way an hour before, and `test_a_count_only_a_date_backs_warns` caught that one.
- **Cause:** a module reads its last value for a name, and neither ruff nor mypy says anything when a constant is given again with the same type.
- **Rule:** Say it once. `test_layers.py` now fails when a module gives one constant two values.

### 2026-12-29 A line after a job's bullets took the next job with it

- **Symptom:** keeping "Technologies: Python" in the job above also moved whole jobs into it, seen by reading 2,000 made-up resumes before and after.
- **Cause:** the rule looked at the blank lines alone, not at whether the lines left still named the next job.
- **Rule:** Measure a filter before keeping it.

### 2026-12-29 Where you live read as a second country

- **Symptom:** a sentence with a citizenship and a home town in it warned beside a source that gives the citizenship, seen on drafts the change wasn't written from.
- **Cause:** the countries were looked for in a window around the status, not in the words that belong to it.
- **Rule:** Phrase family, not phrase. The table has the look-alikes now.

### 2026-12-29 A warning on half of what's true in a letter

- **Symptom:** the warning for a sentence no line of your sources is like came up on 24 of 50 ordinary true letter lines, read by hand from three invented people's records.
- **Cause:** it was measured on drafts that retell a record, and a letter also says what's true and on no record.
- **Rule:** Measure a filter before keeping it: data the change wasn't designed from includes the ordinary true text it should leave alone, not only the drafts at hand.
