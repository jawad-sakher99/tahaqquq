# Matching benchmark

**All data here is synthetic.** `bank-sim` invents the payers, the payments and the statements, and it knows the right answer
for every row because it made the row. No real statement was used. These numbers show that the engine follows its rules.
They do not predict how many payments of a real bank account will match.

Measured on 2026-12-24: 5 seeds with 10,000 transactions each, 50,000 in total.

## Results

Engine version 2

| Situation | Rows | Confirmed | Wrongly confirmed | Review, right answer shown | Review, right answer not shown | Unmatched | Rules |
|---|---|---|---|---|---|---|---|
| `clean` | 20887 | 20887 | 0 | 0 | 0 | 0 | M1 20887 |
| `code_typo` | 3200 | 0 | 0 | 3200 | 0 | 0 | M4 3199, M6 1 |
| `missing_code` | 3276 | 0 | 0 | 3230 | 46 | 0 | M5 711, M6 2565 |
| `wrong_amount` | 2539 | 0 | 0 | 2539 | 0 | 0 | M2 2539 |
| `several_people` | 1699 | 0 | 0 | 1699 | 0 | 0 | M3 1699 |
| `instalments` | 2508 | 0 | 0 | 2508 | 0 | 0 | M2 2508 |
| `duplicate` | 1876 | 0 | 0 | 1876 | 0 | 0 | M1 1238, M7 638 |
| `late` | 1222 | 0 | 0 | 1222 | 0 | 0 | M7 1222 |
| `unrelated` | 3318 | 0 | 0 | 0 | 2422 | 896 | M5 809, M6 1613, M8 896 |
| `outgoing` | 3260 | 0 | 0 | 0 | 0 | 3260 | M8 3260 |
| `repeated_name` | 2456 | 1228 | 0 | 1220 | 8 | 0 | M1 1228, M5 261, M6 967 |
| `truncated_note` | 1242 | 0 | 0 | 1232 | 10 | 0 | M4 259, M5 249, M6 734 |
| `cancelled` | 813 | 0 | 0 | 813 | 0 | 0 | M7 813 |
| `shared_code` | 1704 | 0 | 0 | 852 | 852 | 0 | M1 984, M2 720 |

- Wrong automatic confirmations: 0 (gate: 0)
- Certain payments confirmed: 22115 of 22115 (gate: all)
- Typos with the right answer among the suggestions: 100.00% (gate: 95%)
- Result: passed

Ten seeds that were never used while the engine was changed (900001 to 900010, 100,000 transactions) also pass: 0 wrong
confirmations, 43,964 of 43,964 certain payments confirmed, and the right payer shown for all 6,654 typos.

How to read the table:

- **Confirmed** is right only if the payer, the amount and the permission to confirm all agree with the answer key.
- **Right answer shown** means every expected payer is among the suggestions. It does not mean it is the first one.
- For `unrelated` no answer is right, so a row in review shows only false suggestions. These come from the name and amount alone.
  Here about 70% of the unrelated rows get one, because thousands of open requests share 8 prices and 47 name parts. Nobody is
  marked as paid by them, but a person has to look.
- `repeated_name` has two rows for each pair: the one with a code is confirmed, the one without goes to review.
- `shared_code` shows the right answer for one of the two rows. Nothing in the other row names the person who really paid.

Weak points of this version:

- In `missing_code`, `repeated_name` and `truncated_note` the right payer is not shown in some rows. M6 shows at most five candidates, and
  sometimes a namesake fits better, so that rule M5 names the wrong person as the clear winner. It is still only a suggestion.
- Some spellings are still read as other names, for example معاذ and "Moaz", or علاء الدين in two words and "Alaaeddin" in one.

Version 2 changed only how names are compared and how fast. On the same five seeds, rows of `missing_code`, `repeated_name` and
`truncated_note` that were matched to nobody went from 124 to 0, and rows where the right payer was not shown from 187 to 64. The price is a
few more false suggestions for `unrelated` money: 2,422 instead of 2,337.

## Commands

From `bank-sim/`, with the Python of `backend/.venv`:

```
python -m bank_sim benchmark --seeds 1 2 3 4 5 --count 10000
python -m bank_sim benchmark --seeds 900001 900002 900003 900004 900005 900006 900007 900008 900009 900010
```

It fails if a gate is missed. The same gates run in pytest with the seeds 1, 2, 3 and 20261224, one at a time, from `backend/`:

```
python -m pytest tests/unit/test_matching_benchmark.py
```

## Gates

| Gate | Limit |
|---|---|
| Wrong automatic confirmations | 0 |
| Valid code, exact amount, nothing unclear: confirmed | 100% |
| Code with a typo: right payer among the suggestions | at least 95% |

## What the simulator does not cover

The simulator is kinder than real life. The first two points matter most, because they can lead to a wrong confirmation.

1. **A copied code whose owner has not paid.** In `shared_code` both people pay in the same statement, so the engine sees the code twice and
   stops. If only the friend who copied the code pays the same price, M1 confirms the owner of the code. The sender's
   name does not stop it, because relatives often pay for each other. The engine cannot know this. Undo exists for it.
2. **More than one mistake in a code.** Every simulated typo is one wrong character, which the check character always catches. About 1 in 32
   codes with two wrong characters pass the check. Such a code also has to belong to another open request with the same price. In a separate
   trial with 5,000 codes and 2,000,000 random double mistakes, 8 hit another payer's code. The trial is not part of the command.
3. **Other kinds of typo.** Missing, extra and swapped characters and a damaged `TQ` are not generated. Unit tests cover them one by one,
   so the typo share above is for wrong characters only.
4. **Tidy notes.** Codes stand apart from the text. Direction marks, Arabic words touching the code, Persian digits, punctuation and
   codes glued to words are only in the unit tests. We do not know how real banks cut, wrap or change notes.
5. **Names from one short list.** 28 first names and 19 family names with a few usual spellings. The engine and the simulator were
   written in the same project, so they may share the same blind spots. Company names, nicknames and
   names cut by the bank are missing.
6. **Amounts.** Wrong amounts differ by 20 to 80%. Transfer fees and differences of a few fils are only in the unit tests.
7. **One pass.** All rows are matched once, before anyone confirms, rejects or undoes anything. Several imports, partial payments that
   change what is due and overlapping statements are not part of it.
8. **Only the engine.** Reading the file, the database and the service that applies a decision are tested elsewhere. The state of
   a request (closed, cancelled, paid) is given, not worked out from dates.
9. **The mix is invented.** The share of each situation is a guess, so no overall percentage from this table is meaningful.
10. **Speed.** This run is not a speed test. A unit test compares 20,000 rows without a code with 5,000 requests at one price. It
    may take 60 seconds and took about 8 on the development computer. Version 1 took 106.
