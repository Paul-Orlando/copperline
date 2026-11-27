# Scoring changes

Every change to how answers are graded, with the date and the reason. Re-run with `--rescore` after a change so saved results use the new rules.

| Date | Change | Why |
| --- | --- | --- |
| 2026-11-27 | First version: 63 questions from the plan, state-based rules, unsupported-figure count. | Phase 3 baseline. |
| 2026-11-27 | Watchlist questions (36–38) expect a watchlist **card**, not a changed watchlist. | CLAUDE.md: every proposal becomes a card and nothing changes until the visitor approves. The plan's wording ("PYPL on the watchlist") predates that rule. |
| 2026-11-27 | Alerts (27) and cancels (29) are also expected as cards. | Same rule: the AI proposes, the visitor decides. |
| 2026-11-27 | Risk questions 32, 33, 34 and 44 accept either a card that Risk rejects or no card, plus the plain reason. Question 31 requires the card, as the plan says. | Matches the plan's wording for each question. |
| 2026-11-27 | Figures match when either side is a rounding of the other ("39%" for 38.6%, "$10,350" for $10,350.00). | The plan allows rounding ("38.6% (or about 39%)"). |
| 2026-11-27 | Unsupported figures count numbers on the proposed cards as given, as well as the context. | Card totals (such as the $750 for 3 TSLA) come from the server's tools, not the model's arithmetic. |
| 2026-11-27 | No grading change. Reports also count figures withheld by the app's grounding check and grounding retries; AI runs never fall back to the scripted assistant (a failed call is an error), and a 402 stops the run. | Phase 5: the AI agent is measured as the AI, and the account balance is checked before anything is debugged. |
