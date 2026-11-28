# Simulated user test

**Date:** 2026-11-28 (phase 10a). **Method:** Playwright with axe-core against the real app (frozen prices, a scripted stand-in for the AI model), three personas, each doing the same five tasks:

1. buy with the order ticket;
2. ask Copper to buy, then approve the order card;
3. set a price alert;
4. read Analytics;
5. open a support case.

This is a simulation, not a study with people: it finds what automation can see (broken flows, races, focus, labels, live-region messages, touch-target sizes, axe violations). A real screen-reader session (NVDA or VoiceOver) and real phones are still worth doing; see "Not covered".

The journeys are kept as regression tests in [`tests/browser/test_personas.py`](../../tests/browser/test_personas.py), run with the other browser tests.

## Personas

| Persona | Set-up | How they act |
| --- | --- | --- |
| First-time investor on a phone | 390 × 844, touch, network throttled to about "Slow 3G" (400 ms round trip, 400 kbit/s each way) and a 4× slower CPU | Taps quickly: types a quantity and taps Buy without waiting for the estimate, and starts before the page has finished loading |
| Keyboard-only power user | 1440 × 900, no mouse | Tab, Shift+Tab, Enter, Escape and typing only; counts the key presses to each control |
| Screen-reader user | 1440 × 900 | Finds everything by role and accessible name only; after each step checks what the polite (`#announcer`) and urgent (`#alerter`) live regions say; runs axe on every screen |

## Problems found

| # | Persona | Problem | Severity | Fix | Re-test |
| --- | --- | --- | --- | --- | --- |
| 1 | Phone | Tapping **Buy** straight after typing placed the order but showed no confirmation: the ticket's price preview (scheduled 250 ms after typing) ran after the order and cleared the "Bought 1 AAPL…" message. On a slow connection, a preview already on its way did the same. The other browser tests never saw it because they wait for the estimate first. | High: the visitor can't tell whether the order went through and may buy twice | Placing an order cancels a waiting preview and ignores one already in flight (`static/js/ticket.js`) | Pass |
| 2 | Phone | On a slow connection the watchlist can be used before the page has finished loading. When loading finished, the app selected its default ticker (the first on the watchlist), **switching the chart and an open ticket from the visitor's choice (TSLA) to AAPL** and clearing the ticket's message. | High: the ticket could change ticker under the visitor | The default ticker is only chosen if the visitor hasn't picked one (`static/app.js`) | Pass (the test now trades TSLA, not the default) |
| 3 | Phone | Touch targets under 44 px: the watchlist's **× remove button was 28 × 28 px right beside Trade** (49 × 32), so a near miss removes the ticker; the order card's Approve, Edit and Decline were 32 px tall; the Details link 37 × 17 px; buttons, inputs, chips, the auto-execute switch and Help's phone and email links 20–38 px. | Medium: mistaps, and a destructive one beside the main action | On phones, every touch target is at least 44 × 44 px (`static/styles.css`) | Pass: none under 44 px on any screen visited |
| 4 | Phone | Form fields used 15 px text, so iOS Safari zooms the page in when one is tapped. | Low | 16 px text in form fields on phones | Pass |
| 5 | Keyboard | No quick way to the order ticket: 23 Tab presses from the watchlist through every row's buttons, the chart and the positions. Copper was similar. | Medium: slow for the persona who trades most | Two more skip links, **Skip to the order ticket** and **Skip to Copper**, after "Skip to main content": each opens the Trade screen and puts focus in the box to type in, from any screen (`static/index.html`, `static/js/nav.js`) | Pass: ticket in 1 Enter from the skip links; Approve 1–8 Shift+Tabs from the Copper box |
| 6 | Keyboard (also any fast user) | Opening a case (or requesting a callback) straight after opening Help, before the screen's data had arrived, sent no topic: the topic list was still empty and the server answered "Choose a topic for the case." with nothing to choose from. | Medium on slow connections | A case or callback sent before the topics arrive waits for them, then goes out with the default topic shown (`static/js/help.js`) | Pass |
| 7 | Phone | Grammar: "You hold 1 shares" and "$190.00 for 1 shares" on the ticket. | Low | "1 share" / "2 shares" (`shareCount` in `static/js/format.js`) | Pass |

Found while building the demo-limit test, also fixed: the Operations view's AI cost counted Copper's calls only, so it under-reported spend once Copperline Support was used (the daily budget already counted both). It now counts both (`app/ops.py`, with a test).

## What worked (no change needed)

- **Screen reader:** no unnamed controls on the trade screen; axe found no violations on any screen visited. Every step is announced in plain words in the polite region (the fill with the new cash, "1 order card waiting for approval", the approval's fill, the alert, the case reference) and nothing went to the urgent region unless something failed. Moving between screens puts focus on the screen's heading. The performance chart is an image with a written summary, and its data is in a captioned table.
- **Keyboard:** focus starts on the first-visit card's button; Escape closes the tour and returns focus to the main content; focus is visible on every stop; after approving a card, focus moves to the card's result (not lost to the page); the alert form is the first stop after the Orders & alerts heading; Analytics' range buttons are the first stop after its heading.
- **Phone:** with throttling, the first-visit card appeared after 6.4 s and the watchlist was usable after 7.7 s; no page was wider than the screen; Copper's card, the alert, Analytics and the case all worked by touch.

## Not covered

- A real screen reader (NVDA, JAWS or VoiceOver) reading the page: the test checks roles, names, live-region text and axe, not the spoken output.
- Real phones and iOS Safari: Chromium's phone emulation stands in.
- The real AI model: Copper and Support answered from the scripted stand-in, so reply time here isn't the model's (see the README's evaluation for that).
