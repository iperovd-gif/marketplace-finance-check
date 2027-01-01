# Contributing / Как помочь

Report incorrect calculations with the marketplace, policy date, reference
URL, expected vs actual output, and a **synthetic** minimal example. Never
attach seller reports, real customer data, API keys, or posting identifiers.

1. Reproduce the issue with a unit test.
2. Keep arithmetic in Decimal and missing fields distinct from zero.
3. Document the effective date and scope of any tariff rule.
4. Run `python -m unittest discover -s tests -v` before submitting changes.

This project values precise scope and reproducible evidence over broad claims of
financial accuracy.
