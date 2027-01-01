import copy
import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from marketplace_finance_check.core import (
    audit_ozon, audit_wb, comparison, coverage_days, money, ozon_commission
)

EX = Path(__file__).resolve().parents[1] / "examples"
def load(name):
    return json.loads((EX / name).read_text(encoding="utf-8"))
START = date(2026, 12, 28)
END = date(2027, 1, 3)


class OzonChecks(unittest.TestCase):
    def test_december_formula(self):
        self.assertEqual(ozon_commission("4000", "2000", "52"), Decimal("80"))
        self.assertEqual(ozon_commission("4000", "1600", "52"), Decimal("20.80"))

    def test_nonlinear_not_mean_price(self):
        a = ozon_commission("400", "150", "47")
        b = ozon_commission("400", "280", "47")
        avg = ozon_commission("400", "215", "47")
        self.assertNotEqual((a + b)/2, avg)

    def test_zero_and_blank(self):
        self.assertEqual(money("0"), Decimal(0))
        for value in (None, "", True, "NaN", "Infinity", "invalid"):
            self.assertIsNone(money(value))
        self.assertEqual(comparison(None, Decimal(0))["status"], "unavailable")

    def test_invalid_rate_or_basis(self):
        for args in (("100", "110", "40"), ("100", "90", "101"), ("0", "0", "40"), ("100", "", "40")):
            self.assertIsNone(ozon_commission(*args))

    def test_ozon_demo(self):
        out = audit_ozon(load("ozon.json"))
        self.assertEqual(out["counts"], {"commission_match": 2, "direct_match": 1, "direct_difference": 1})
        self.assertEqual(out["rows"][1]["direct_transport"]["difference_actual_minus_expected"], "5")

    def test_missing_and_unverified(self):
        row = load("ozon.json")[0]
        row["billed_commission"] = None
        row["direct_transport_verified"] = False
        out = audit_ozon([row])["rows"][0]
        self.assertEqual(out["commission"]["status"], "unavailable")
        self.assertEqual(out["direct_transport"]["status"], "unavailable")

    def test_exclude_duplicate_and_old(self):
        row = load("ozon.json")[0]
        row["order_date"] = "2026-11-30"
        out = audit_ozon([row, row])
        self.assertEqual(out["counts"]["commission_unavailable"], 2)
        self.assertIn("missing_or_duplicate_line_id", out["rows"][0]["excluded_reasons"])

    def test_return_and_multiquantity_excluded(self):
        row = load("ozon.json")[0]
        for field,value in (("operation", "return"), ("quantity", 2)):
            altered = dict(row, **{field:value})
            self.assertEqual(audit_ozon([altered])["counts"]["commission_unavailable"], 1)


class WBChecks(unittest.TestCase):
    def setUp(self):
        self.s = load("wb_summaries.json")
        self.d = load("wb_details.json")

    def audit(self, summaries=None, details=None, complete=True, start=START, end=END):
        return audit_wb(self.s if summaries is None else summaries,
                        self.d if details is None else details, start, end, complete)

    def test_split_week_sum(self):
        x = self.audit()
        self.assertEqual(x["status"], "matched_control_totals_and_calendar")
        self.assertEqual(x["coverage_by_currency"]["RUB"]["days_covered"], 7)
        self.assertEqual(sum(Decimal(r["checks"]["forPaySum"]["actual"]) for r in x["reports"]), 525)

    def test_open_month_not_full(self):
        x = self.audit(start=date(2027, 1, 1), end=date(2027, 1, 31))
        self.assertEqual(x["coverage_by_currency"]["RUB"]["days_covered"], 3)
        self.assertEqual(len(x["coverage_by_currency"]["RUB"]["missing_days"]), 28)
        self.assertEqual(x["status"], "needs_review")

    def test_missing_report_details(self):
        x = self.audit(details=self.d[:2])
        self.assertEqual(x["reports"][1]["status"], "incomplete")
        self.assertEqual(x["coverage_by_currency"]["RUB"]["days_covered"], 4)
        self.assertEqual(x["reports"][1]["checks"]["forPaySum"]["status"], "unavailable")

    def test_export_not_completed(self):
        x = self.audit(complete=False)
        self.assertEqual(x["status"], "needs_review")
        self.assertIn("export_not_confirmed_complete", x["reports"][0]["reasons"])

    def test_same_rrd_separate_reports_valid(self):
        self.assertEqual(self.audit()["identical_duplicate_rows_skipped"], 0)

    def test_duplicate_identical_and_conflicting(self):
        identical = self.audit(details=self.d + [self.d[0]])
        self.assertEqual(identical["identical_duplicate_rows_skipped"], 1)
        self.assertEqual(identical["status"], "matched_control_totals_and_calendar")
        conflict = self.audit(details=self.d + [dict(self.d[0], forPay="351")])
        self.assertIn("conflicting_detail_rows", conflict["reports"][0]["reasons"])

    def test_seller_scope(self):
        for row in self.s + self.d:
            row["sellerId"] = "A"
        self.assertEqual(self.audit()["status"], "matched_control_totals_and_calendar")
        for row in self.d:
            row["sellerId"] = "B"
        result = self.audit()
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["coverage_by_currency"]["RUB"]["days_covered"], 0)
        for row in self.d:
            row["sellerId"] = "A"
        self.d[0].pop("sellerId")
        self.assertEqual(self.audit()["status"], "needs_review")
        for invalid in (False, None, " ", []):
            self.d[0]["sellerId"] = invalid
            self.assertEqual(self.audit()["status"], "needs_review")

    def test_empty_document_sales_fields(self):
        row = dict(self.d[0], rrdId=3, docTypeName="")
        for field in row.keys() - {"reportId", "rrdId", "currency", "docTypeName"}:
            row[field] = 0
        self.d.append(row)
        self.assertEqual(self.audit()["status"], "matched_control_totals_and_calendar")
        for field in ("forPay", "cashbackDiscount"):
            for value in (999, -1, None, False):
                row[field] = value
                self.assertEqual(self.audit()["status"], "needs_review")
            row[field] = 0

    def test_boolean_is_not_a_numeric_duplicate(self):
        self.d[0]["penalty"] = 0
        other = dict(self.d[0], penalty=False)
        for rows in (self.d + [other], [other] + self.d):
            result = self.audit(details=rows)
            self.assertEqual(result["status"], "needs_review")
            self.assertEqual(result["identical_duplicate_rows_skipped"], 0)
            self.assertIn("conflicting_detail_rows", result["reports"][0]["reasons"])

    def test_money_difference_and_missing(self):
        d = copy.deepcopy(self.d)
        d[0]["deliveryService"] = "31"
        x = self.audit(details=d)
        self.assertEqual(x["reports"][0]["status"], "difference")
        d[0]["deliveryService"] = None
        x = self.audit(details=d)
        self.assertEqual(x["reports"][0]["checks"]["deliveryServiceSum"]["status"], "unavailable")

    def test_missing_summary_payout_control(self):
        self.s[0].pop("paymentSchedule")
        self.assertEqual(self.audit()["reports"][0]["payout_from_summary"]["status"], "unavailable")

    def test_report_id_zero_and_duplicate_summary(self):
        d = self.d + [dict(self.d[0], reportId=0)]
        self.assertEqual(self.audit(details=d)["unassigned_detail_rows"], 1)
        self.assertEqual(self.audit(summaries=self.s + [self.s[0]])["reports"][0]["status"], "incomplete")

    def test_coverage_union(self):
        result = coverage_days([(START, date(2026, 12, 31))]*2, START, END)
        self.assertEqual(result["days_covered"], 4)
        self.assertEqual(result["missing_days"], ["2027-01-01", "2027-01-02", "2027-01-03"])

    def test_different_currencies_not_mixed(self):
        self.s[1]["currency"] = "BYN"
        self.d[-1]["currency"] = "BYN"
        out = self.audit()
        self.assertEqual(out["coverage_by_currency"]["RUB"]["days_covered"], 4)
        self.assertEqual(out["coverage_by_currency"]["BYN"]["days_covered"], 3)


if __name__ == "__main__":
    unittest.main()
