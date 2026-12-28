# Testing "Check a claim"

`run.html` opens the real claim check, types in claims with settled answers, and compares the verdicts. Open it from any web server that serves this repository, or through a preview of a commit.

- `?set=2` or `?set=3` picks another list. `?quick=1` skips the second opinion. `?site=/path/` tests another version on the same address.
- Each list has 20 true and 20 false claims. We chose the answers from well-known reviews and committed each list before testing any version on it.
- "Unsure" means Mixed, Not enough evidence, or a claim the page skipped.

## Results, 28 December 2026

| Version | List 1 | List 2 | List 3 |
| --- | --- | --- | --- |
| A: three papers per claim, most relevant first (**in use**) | 33 right, 6 unsure, 1 wrong | 32 right, 4 unsure, 4 wrong | 35 right, 5 unsure, 0 wrong |
| B: A, but reviews and much-cited papers first, stricter rules | not run | 30 right, 7 unsure, 3 wrong | not run |
| C: B with five shortened papers per claim, new rules | not run | 33 right, 5 unsure, 2 wrong | 31 right, 9 unsure, 0 wrong |

## RocketCheck 1.1, trained and not released

On 28 December 2026 we retrained RocketCheck on Evidence Inference and our own practice sentences. The work is on the `rocketcheck-1.1` branch.

| | Version 1 (in use) | Version 1.1 |
| --- | --- | --- |
| "No effect" studies read as support (PubMedQA, 82) | 39 | **10** |
| Correct study conclusions called the opposite of their abstract (350) | **70** | 161 |
| Conclusions matched with the wrong study, accepted anyway (350) | **5** | 55 |
| Whole claims, alone, with three real papers each (120) | not run | 57 right, 49 unsure, 14 wrong |

The site uses RocketCheck to question points in answers, which is what the second and third rows measure. Better test scores hid that. Next time, train on whole conclusions matched with right and wrong abstracts, and check those two rows first.

What we learned:

- B looked better when we read the paper lists by hand, and was not. Much-cited papers pushed out ones that were on the subject. We put A back.
- A gets 100 of 120 right and 5 wrong. It got 59 of 60 true claims right. On the 60 false ones it got 41 right, was unsure on 14, and called 5 supported.
- Three of A's 15 unsure results were claims the page skipped: one had a dotted abbreviation and two had only three words. That is fixed, but the scores above are from before the fix.
- One run per version. The AI model answers a little differently each time, so gaps of two or three claims mean little.
