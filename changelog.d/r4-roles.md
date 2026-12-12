### Fixed

- A plain denial with a contraction, such as "I haven't used Spark in production" or "I didn't hold a safety certification", is no longer blocked as the claim it denies. The example's `"n't\b"` under `[guard] disclaimers` was read by TOML as a backspace; workspaces copied from it need no change, since Pyrite now reads a `\b` in double quotes as the word boundary you wrote, and `pyrite doctor` notes where one is.
