"""Pure, local reconciliation functions. No networking or credential handling."""
from collections import defaultdict
from itertools import chain
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

ZERO = Decimal("0")
DEFAULT_TOLERANCE = Decimal("0.02")
POLICY_START = date(2026, 12, 1)


def money(value):
    """Missing, non-finite, boolean and invalid values are never zero."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() else None


def decimal_text(value):
    return None if value is None else format(value, "f")


def comparison(expected, actual, tolerance=DEFAULT_TOLERANCE):
    delta = actual - expected if expected is not None and actual is not None else None
    return {
        "expected": decimal_text(expected),
        "actual": decimal_text(actual),
        "difference_actual_minus_expected": decimal_text(delta),
        "status": "unavailable" if delta is None else
                  "match" if abs(delta) <= tolerance else "difference",
    }


def iso_day(value):
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def nonnegative(value):
    v = money(value)
    return v if v is not None and v >= ZERO else None


def ozon_commission(tariff_price, adjusted_realization, effective_rate_pct):
    """Ozon post-2026-12-01 sales remuneration model, before rounding.

    Effective rate already includes applicable confirmed modifiers.
    Adjusted realization includes any eligible partner loyalty amount.
    Inputs are positive normalized RUB amounts and percentage points.
    """
    p = nonnegative(tariff_price)
    x = nonnegative(adjusted_realization)
    r = nonnegative(effective_rate_pct)
    if p is None or p <= 0 or x is None or r is None or r > 100 or x > p:
        return None
    nominal = p * r / 100
    return max(nominal / 100, nominal - (p - x))


def audit_ozon(rows, tolerance=DEFAULT_TOLERANCE):
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("Ozon input must be an array of objects")
    results = []
    counts = defaultdict(int)
    # A true duplicate/missing source identifier is ambiguous, not a second sale.
    identities = defaultdict(int)
    for row in rows:
        identity = row.get("line_id")
        if isinstance(identity, str) and identity.strip():
            identities[identity] += 1
    for i, row in enumerate(rows, 1):
        reasons = []
        identity = row.get("line_id")
        day = iso_day(row.get("order_date"))
        scheme = row.get("scheme")
        quantity = money(row.get("quantity"))
        if not isinstance(identity, str) or not identity.strip() or identities[identity] != 1:
            reasons.append("missing_or_duplicate_line_id")
        if day is None or day < POLICY_START:
            reasons.append("missing_or_out_of_scope_order_date")
        if scheme not in ("FBO", "FBS") or row.get("operation") != "sale" or quantity != 1:
            reasons.append("unsupported_scheme_operation_or_quantity")
        if row.get("basis_verified") is not True:
            reasons.append("unverified_basis")
        if reasons:
            comm = comparison(None, None, tolerance)
            direct = comparison(None, None, tolerance)
        else:
            comm = comparison(ozon_commission(row.get("tariff_price"),
                                              row.get("adjusted_realization"),
                                              row.get("effective_rate_pct")),
                              nonnegative(row.get("billed_commission")), tolerance)
            # Direct transport is only compared when the input describes the exact same shipment,
            # verified route/volume/tariff regime and positive fee convention.
            direct = comparison(nonnegative(row.get("expected_direct_transport"))
                                if row.get("direct_transport_verified") is True else None,
                                nonnegative(row.get("billed_direct_transport")), tolerance)
        counts["commission_" + comm["status"]] += 1
        counts["direct_" + direct["status"]] += 1
        results.append({"row": i, "scheme": scheme if scheme in ("FBO", "FBS") else None,
                        "commission": comm, "direct_transport": direct, "excluded_reasons": reasons})
    return {"scope": "single-unit Ozon FBO/FBS positive sales; no returns/monthly service coefficient",
            "rows": results, "counts": dict(counts)}


# Published WB API control field pairs. Amounts are in the report's own currency.
WB_FIELDS = {
    "forPaySum": ("forPay", "sales"),
    "deliveryServiceSum": ("deliveryService", "plain"),
    "paidStorageSum": ("paidStorage", "plain"),
    "paidAcceptanceSum": ("paidAcceptance", "plain"),
    "penaltySum": ("penalty", "plain"),
    "deductionSum": ("deduction", "plain"),
    "additionalPaymentSum": ("additionalPayment", "plain"),
    "cashbackAmountSum": ("cashbackAmount", "minus_returns"),
    "cashbackCommissionChangeSum": ("cashbackCommissionChange", "minus_returns"),
    "cashbackDiscountSum": ("cashbackDiscount", "sales"),
}
WB_PAYOUT_DEDUCTIONS = ("deliveryServiceSum", "paidStorageSum", "paidAcceptanceSum",
                        "penaltySum", "deductionSum", "additionalPaymentSum",
                        "cashbackAmountSum", "cashbackCommissionChangeSum", "paymentSchedule")


def seller_scope(summaries, details):
    """Legacy exports may omit sellerId entirely. Never mix tagged and untagged rows."""
    seller = None
    missing = False
    for row in chain(summaries, details):
        if "sellerId" not in row:
            missing = True
            continue
        value = row["sellerId"]
        if type(value) not in (str, int) or not str(value).strip():
            return "invalid_seller_id"
        if seller is not None and seller != value:
            return "mixed_seller_ids"
        seller = value
    if seller is None:
        return "not_provided"
    return "partial_seller_ids" if missing else "consistent"


def same_json(a, b):
    """Python compares False == 0 and True == 1, even inside containers."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_json(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b))
    return a == b


def wb_key(row):
    rid, currency = row.get("reportId"), row.get("currency")
    if isinstance(rid, bool) or not isinstance(rid, (str, int)) or not str(rid).isdigit():
        return None
    if int(rid) <= 0 or not isinstance(currency, str) or not currency.strip():
        return None
    return str(int(rid)), currency


def sum_details(rows, field, mode):
    if not rows:
        return None
    total = ZERO
    for row in rows:
        doc = row.get("docTypeName")
        if mode == "sales" and doc not in ("Продажа", "Возврат"):
            # No sale contribution, but missing document type differs from an explicit empty type.
            if doc != "" or money(row.get(field)) != ZERO:
                return None
            continue
        if mode == "minus_returns" and (doc is None or doc not in ("Продажа", "Возврат", "")):
            return None
        amount = money(row.get(field))
        if amount is None:
            return None
        total += amount * (-1 if mode in ("minus_returns", "sales") and doc == "Возврат" else 1)
    return total


def coverage_days(intervals, start, end):
    """Union of verified report date intervals, never prorates money.
    A full calendar is not proof every report type was issued or retrieved."""
    if start is None or end is None or start > end or (end - start).days > 366:
        raise ValueError("Coverage range must be a valid inclusive span of at most 367 days")
    expected = {start + timedelta(days=i) for i in range((end - start).days + 1)}
    covered = set()
    for lo, hi in intervals:
        lo, hi = max(lo, start), min(hi, end)
        if lo <= hi:
            covered.update(lo + timedelta(days=i) for i in range((hi - lo).days + 1))
    return {"from": start.isoformat(), "to": end.isoformat(), "days_expected": len(expected),
            "days_covered": len(covered), "missing_days": [d.isoformat() for d in sorted(expected-covered)],
            "status": "calendar_covered" if covered == expected else "calendar_incomplete"}


def audit_wb(summaries, details, start, end, terminal_204=False, tolerance=DEFAULT_TOLERANCE):
    """Compare exported WB list and detail arrays, grouped by report ID and currency.
    The caller must attest that all required pages finished (HTTP 204).
    Audit cannot authenticate the file or establish report issuance."""
    for name, value in (("summaries", summaries), ("details", details)):
        if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
            raise ValueError(name + " must be an array of objects")
    scope = seller_scope(summaries, details)
    invalid_scope = scope not in ("consistent", "not_provided")
    meta = defaultdict(list)
    bad_summary = 0
    for row in summaries:
        key = wb_key(row)
        if key is None:
            bad_summary += 1
        else:
            meta[key].append(row)
    groups = defaultdict(list)
    seen = {}
    conflicts = set()
    missing_cursor = set()
    duplicate_count = 0
    unassigned = 0
    for row in details:
        key = wb_key(row)
        if invalid_scope or key is None or key not in meta:
            unassigned += 1
            continue
        raw_cursor = row.get("rrdId")
        if isinstance(raw_cursor, bool) or not isinstance(raw_cursor, (str, int)) or not str(raw_cursor).isdigit() or int(raw_cursor) <= 0:
            missing_cursor.add(key)
            continue
        rowkey = (*key, str(int(raw_cursor)))
        if rowkey in seen:
            if same_json(row, seen[rowkey]):
                duplicate_count += 1
            else:
                conflicts.add(key)
            continue
        seen[rowkey] = row
        groups[key].append(row)
    intervals = defaultdict(list)
    results = []
    for key, records in sorted(meta.items()):
        r = records[0]
        lo, hi = iso_day(r.get("dateFrom")), iso_day(r.get("dateTo"))
        typ = r.get("reportType")
        reasons = []
        if invalid_scope:
            reasons.append(scope)
        if len(records) != 1:
            reasons.append("duplicate_summary_id_currency")
        if not lo or not hi or lo > hi:
            reasons.append("invalid_dates")
        if isinstance(typ, bool) or typ not in (1, 2):
            reasons.append("unknown_report_type")
        if key in conflicts:
            reasons.append("conflicting_detail_rows")
        if key in missing_cursor:
            reasons.append("missing_or_invalid_rrdId")
        rows = groups[key]
        if not rows and not invalid_scope:
            reasons.append("no_detail_rows")
        if terminal_204 is not True:
            reasons.append("export_not_confirmed_complete")
        checks = {}
        for label, (field, mode) in WB_FIELDS.items():
            checks[label] = comparison(money(r.get(label)),
                                       None if key in conflicts or key in missing_cursor else sum_details(rows, field, mode),
                                       tolerance)
        for_pay = money(r.get("forPaySum"))
        charges = [money(r.get(field)) for field in WB_PAYOUT_DEDUCTIONS]
        modeled_payout = for_pay - sum(charges) if for_pay is not None and all(x is not None for x in charges) else None
        payout = comparison(modeled_payout, money(r.get("bankPaymentSum")), tolerance)
        # Reconciled per-report, not "financially closed month".
        checks_status = [c["status"] for c in checks.values()] + [payout["status"]]
        status = "incomplete" if reasons or "unavailable" in checks_status else (
            "difference" if "difference" in checks_status else "matched_control_totals")
        if status == "matched_control_totals":
            intervals[key[1]].append((lo, hi))
        results.append({"report_id": key[0], "currency": key[1], "report_type": typ,
                        "from": r.get("dateFrom"), "to": r.get("dateTo"), "rows": len(rows),
                        "status": status, "reasons": reasons, "checks": checks,
                        "payout_from_summary": payout})
    currencies = sorted({key[1] for key in meta})
    return {"scope": "WB weekly list/detail controls; distinct currencies; calendar coverage only",
            "seller_id_check": scope,
            "terminal_204_attested": terminal_204 is True, "bad_summary_rows": bad_summary,
            "unassigned_detail_rows": unassigned, "identical_duplicate_rows_skipped": duplicate_count,
            "reports": results,
            "coverage_by_currency": {c: coverage_days(intervals[c], start, end) for c in currencies},
            "status": "needs_review" if bad_summary or unassigned or not results or
                      any(r["status"] != "matched_control_totals" for r in results) or
                      any(coverage_days(intervals[c], start, end)["status"] != "calendar_covered" for c in currencies)
                      else "matched_control_totals_and_calendar"}
