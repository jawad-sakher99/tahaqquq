# 0001: Explainable matching rules

Date: 2026-12-24. Status: accepted.

## Context

The engine decides whether money in a bank statement pays a request. Telling an organiser that someone paid when
they did not is the worst error the product can make. Leaving a certain payment for a person costs a few seconds.

## Decision

A pure function applies fixed rules and returns, for every transaction, the rule, a score and the reasons. Only M1 confirms.

| Rule | Condition | Result |
|---|---|---|
| M1 | The note holds one code and nothing else that looks like one. It belongs to one open request, and the amount is exactly what is due | Confirm |
| M2 | As M1, with another amount | Review |
| M3 | Several codes, all of open requests, and the amount is their total | Review, ready split |
| M4 | No usable code, one open request within one character, exact amount | Review |
| M5 | No usable code, exact amount, similar name, inside the dates, a clear winner | Review |
| M6 | Several possibilities, or codes that do not add up | Review, at most 5, none preselected |
| M7 | A code of a cancelled, closed or paid request | Review |
| M8 | Nothing fits, or the money went out | Unmatched |

Where the rules overlap, the more careful one wins:

- A code counts for M1 only with `TQ`, a word boundary on both sides and the right check character. Without its prefix, glued to
  Latin letters or digits, or with other punctuation inside, it is at most a suggestion.
- A second code, or the start of one, stops M1, even if it is unknown or unreadable: the payer may have paid for two people.
- One late or cancelled request among several codes makes the whole transaction M7.
- If two transactions carry the same code, neither is confirmed. M1 needs the full amount due, so together they always exceed it.
- A rejected pair is never suggested again, and the other codes in that note can no longer reach M1.
- A request confirmed in a run is no longer a candidate for the other transactions of that run.

The check character is Luhn mod 32, which catches every single wrong character and every swap of neighbours except 0 with Z.
New codes never contain 0 next to Z, so that swap cannot turn one of our codes into another.

Names are reduced to consonants in one alphabet and compared word by word. A word with two plausible readings keeps both: "Alomari" has
an article and "Alawneh" does not, and ذ is written "th" or "dh". They only lead to M5 or M6.

## Consequences

- Every result can be explained in a sentence, repeated and tested. Input order does not matter.
- Some correct payments wait for a person, for example two instalments with one code in the same run.
- A change to a rule needs a new `ENGINE_VERSION`, which is stored with each suggestion.

## Rejected

- **A learned model or one weighted score.** It cannot promise zero wrong confirmations or explain itself.
- **Confirming on name and amount.** Names repeat, and everyone in a collection often owes the same amount.
- **Confirming a corrected typo.** The correction is a guess, and a wrong guess marks another person as paid.
