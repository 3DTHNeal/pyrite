### Security

- A save that states a name listed under "Do not use" in `facts.md`, in the fact bank, the master resume or the master letter, now asks for a code, as taking the name off the list does. A name with no pattern under `[guard] forbidden` is blocked only while no source states it, so such a line used to let drafts use it with no code. A daily run stopped by such a change says so too.
- **Import resume** and **Import facts** refuse a `.docx` that would unpack to more than 50 MB, before reading it, so a small file can't fill the dashboard's memory.
