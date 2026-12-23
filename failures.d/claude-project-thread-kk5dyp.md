### 2026-12-23 a renamed button kept its old name in other places

- **Symptom:** review and QA found the job panel, a pill's tooltip, the page's intro and the closing notice naming **Tailor this one first** on jobs that no longer had it.
- **Cause:** each place wrote the button's name, and whether it's offered, for itself, so changing the row changed only the row.
- **Rule:** Say it once, decide it once: `tailorFirstLabel()` names the button and `tailoringCanGoFirst()` says who has it, and each place reads them.
