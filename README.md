# Marketplace Finance Check

[Документация на русском](README.ru.md)

**An offline financial reconciliation toolkit for marketplace sellers and developers.**
Сверка начислений Ozon и полноты финансовых отчётов Wildberries. Без ключей API,
серверов и передачи данных. Python 3.10+; CLI uses only the standard library.

> Early release (0.1.0). This is an independent diagnostic utility, not an
> official Ozon/Wildberries product, accounting statement, or a full profit
> calculator. Check current tariffs and contract conditions before acting.

## What it checks / Что проверяет

- **Ozon**: compare modeled December 2026 sales remuneration against actual
  commission for a verified single-unit FBO/FBS sale; compare expected and
  actual *direct transport* on the identical verified shipment. Missing,
  ambiguous or out-of-scope lines are excluded rather than counted as zero.
- **WB**: reconcile weekly summary and detailed rows by report ID and
  currency, including sale/return signs, support for negative adjustments,
  duplicate/conflicting detail rows, control totals and payout calculated
  from summary fields; mark calendar gaps instead of calling a partial month
  closed. No proration of a cross-month report.

Ozon December rule is nonlinear; a calculation on the average price cannot
replace a mean of per-order calculations. WB report validity and full calendar
coverage are separate questions. This tool reports monetary differences and
coverage, not a guarantee of contractual accuracy.

## Quick start / Быстрый старт

Clone the repository and run from its root; no dependencies or installation
are needed:

```bash
python -m marketplace_finance_check ozon examples/ozon.json
python -m marketplace_finance_check wb examples/wb_summaries.json examples/wb_details.json \
  --from 2026-12-28 --to 2027-01-03 --terminal-204
python -m unittest discover -s tests -v
```

All examples are synthetic. The Ozon example has two matched commission
lines and one direct-transport discrepancy of 5 RUB. The WB example
reconciles two reports covering seven calendar dates across New Year;
try Jan 1–31 instead and the month is incomplete. Package installation is
optional: `python -m pip install .`.

The CLI emits a JSON report. Exit code 0 = comparable checks matched,
2 = a difference, unavailable result, or coverage issue; 1 = input error.
(The optional `--tolerance 0.02` is an absolute monetary tolerance, supplied
before the subcommand. It is not a contractual threshold.)

## Input contract / Форматы входных данных

### Ozon: normalized JSON array (not a raw Seller API response)

| Field | Meaning |
| --- | --- |
| line_id | Locally unique reference to an exact accrual line |
| order_date | Actual order date in Moscow time, YYYY-MM-DD |
| scheme | FBO or FBS |
| operation | sale; returns are not modeled |
| quantity | 1 only |
| basis_verified | true only when all price/rate inputs and applicability are confirmed |
| tariff_price | Positive tariff calculation price (PCT), RUB |
| adjusted_realization | Realization amount including only applicable confirmed partner-loyalty amounts for the formula; not the buyer price by default |
| effective_rate_pct | Confirmed effective commission percentage after applicable modifiers (e.g. 52 means 52%) |
| billed_commission | Actual commission for this line, positive expense RUB |
| direct_transport_verified | true only if exact shipment, route, volume and applicable tariff are verified |
| expected_direct_transport | Expected direct transport expense, not all logistics |
| billed_direct_transport | Actual direct transport expense on the same line |

Use decimal strings to preserve exact amounts. Do not mix buyer-facing
price, seller price and tariff base. Negative accrual expenses must be
normalized carefully into positive charges before use; returns or mixed
posting lines must not be treated as sales.

For orders from December 1, 2026, the modeled remuneration is the larger of
1% of nominal remuneration and nominal remuneration less the relevant
additional price discount. The user supplies the verified rate and bases.
The tool does not look up rates, infer price modifiers, model the monthly
service reduction coefficient, handle all accrual types, reconstruct
missing routes or compute margin. A mismatch is a diagnostic to investigate.

### Wildberries: JSON arrays from weekly API list and detailed exports

Use the list and detailed responses from the same **single seller cabinet**,
currency and report frequency (weekly only), without changing the report
dates; include all pages. The required fields appear in
`examples/wb_summaries.json` and `examples/wb_details.json`.
Dates must be YYYY-MM-DD. Numeric fields can be decimal strings. Pass
`--terminal-204` only if you verified the list and detail exports finished
successfully with HTTP 204; a truncated file or an empty result is not proof
of reconciliation. The utility does not collect API data or check that
the platform actually generated every expected report type. The flag in
the example is illustrative.

If any row includes `sellerId`, every row in both files must carry the
same nonblank string or integer ID, including its type. Otherwise reconciliation
stops with `needs_review`. Without IDs, `seller_id_check` is `not_provided`
and you must verify the cabinet yourself. An empty `docTypeName` requires
explicit zeros in both `forPay` and `cashbackDiscount`.

- Sale/return rows recognize the API values `Продажа`, `Возврат`.
- Empty monetary fields stay unavailable, not zero.
- Missing or conflicting IDs and cursors invalidate the affected report.
- Identical repeated rows with the same report ID, currency and row ID are
  counted once; conflicting copies are not reconciled.
- Payout verification uses values from the report summary and is kept
  separate from individual detail controls. This only checks the published
  control fields, not every possible adjustment or cash settlement.
- Coverage is the union of verified report date intervals, by currency,
  clipped to the explicitly requested range. It is not a guarantee of
  report issuance or a day-by-day allocation of money.

## Sources / Источники

- [Ozon: December 2026 remuneration changes](https://seller.ozon.ru/media/news/s-1-dekabrja-schitaem-uslugi-po-novomu/)
- [Ozon: commissions and tariffs](https://seller-edu.ozon.ru/commissions-tariffs/commissions-tariffs-ozon/komissii-tovary-uslugi/)
- [WB developer guide: full sales report export and reconciliation](https://dev.wildberries.ru/en/knowledge-base/articles/01a20b21-e05e-7cbf-89e4-8ac1dac520aa/export-a-sales-report-in-full-and-reconcile-it-with-the-seller-account)

Policy snapshot: January 2027. Tariffs are time-sensitive; contributions
that add a new verified rule should include its effective date and tests.

## Privacy and contribution / Конфиденциальность

The utility processes files locally. It never authenticates, sends data to
the marketplace or changes listings, prices, bids or settings. The files
in `examples/` are artificial, not seller data. Keep real exports and
results outside the repository. Do not post customer/order identifiers in
issues.

Contributions with reproducible synthetic examples, clear sources, and
tests are welcome. See [Contributing](CONTRIBUTING.md) and
[Security](SECURITY.md). Released under the MIT license.
