"""Salary parsing and formatting utilities for Hireco.

Normalizes multi-currency, hourly, monthly, and raw figures to standard LPA
(Lakhs Per Annum, where 1 unit = \u20b9100,000 INR).
"""
import re
from typing import Tuple

USD_TO_INR = 84.0   # Current approximate exchange rates
EUR_TO_INR = 90.0
GBP_TO_INR = 105.0
CAD_TO_INR = 62.0
AUD_TO_INR = 55.0
SGD_TO_INR = 63.0
HKD_TO_INR = 10.8
MXN_TO_INR = 4.2

_NON_SALARY_TERMS = {
    "full-time", "part-time", "contract", "internship",
    "contractual / temporary", "permanent", "freelance",
    "competitive", "n/a", "not specified", "unspecified",
    "negotiable", "doe", "as per industry standards",
}


def parse_salary_to_lpa(salary_str: str) -> Tuple[float, float]:
    if not salary_str:
        return 0.0, 0.0
    s = str(salary_str).strip()
    s_lower = s.lower()
    if s_lower in _NON_SALARY_TERMS:
        return 0.0, 0.0
    if "per task" in s_lower or "per project" in s_lower or "per gig" in s_lower:
        return 0.0, 0.0
    currency = "INR"
    if "$" in s or "usd" in s_lower:
        currency = "USD"
    elif "\u20ac" in s or "eur" in s_lower:
        currency = "EUR"
    elif "\u00a3" in s or "gbp" in s_lower:
        currency = "GBP"
    elif "cad" in s_lower:
        currency = "CAD"
    elif "aud" in s_lower:
        currency = "AUD"
    elif "sgd" in s_lower:
        currency = "SGD"
    elif "hkd" in s_lower:
        currency = "HKD"
    elif "mxn" in s_lower:
        currency = "MXN"
    elif any(k in s_lower for k in ("\u20b9", "inr", "rs", "lpa", "lac", "lakh")):
        currency = "INR"
    else:
        if "k" in s_lower:
            currency = "USD"
    is_hourly = any(h in s_lower for h in ("/hr", "/hour", "per hour", "ph", "p/h", "hourly", "/h"))
    is_monthly = any(m in s_lower for m in ("/month", "/mo", "per month", "pm", "p/m", "monthly", "/m"))
    already_lpa = any(l in s_lower for l in ("lpa", "lacs", "lac", "lakhs", "lakh"))
    def replace_k(match):
        val = match.group(1).replace(",", ".")
        try:
            return str(int(float(val) * 1000))
        except ValueError:
            return match.group(0)
    s_clean = re.sub(r'(\d+(?:[.,]\d+)?)\s*[kK]\b', replace_k, s)
    s_clean = re.sub(r'(?<=\d),(?=\d)', '', s_clean)
    tokens = re.findall(r'\b\d+(?:\.\d+)?\b', s_clean)
    nums = []
    for t in tokens:
        try:
            n = float(t)
            if n > 0:
                nums.append(n)
        except ValueError:
            continue
    if not nums:
        return 0.0, 0.0
    low = min(nums)
    high = max(nums)
    rates = {
        "USD": USD_TO_INR,
        "EUR": EUR_TO_INR,
        "GBP": GBP_TO_INR,
        "CAD": CAD_TO_INR,
        "AUD": AUD_TO_INR,
        "SGD": SGD_TO_INR,
        "HKD": HKD_TO_INR,
        "MXN": MXN_TO_INR,
        "INR": 1.0,
    }
    rate = rates.get(currency, USD_TO_INR)
    def to_annual_lpa(val: float) -> float:
        if is_hourly or (val <= 250 and not already_lpa and currency != "INR"):
            annual = val * 2080
            annual_inr = annual * rate
            return annual_inr / 100000.0
        if already_lpa and val <= 250:
            return val
        if is_monthly or (currency == "USD" and val <= 10000 and not already_lpa and not is_hourly):
            annual = val * 12
            annual_inr = annual * rate
            return annual_inr / 100000.0
        if currency != "INR":
            annual_inr = val * rate
            return annual_inr / 100000.0
        else:
            if val >= 50000:
                return val / 100000.0
            elif val > 250 and val < 50000:
                return (val * 12) / 100000.0
            else:
                return val
    low_lpa = to_annual_lpa(low)
    high_lpa = to_annual_lpa(high)
    if low_lpa > high_lpa:
        low_lpa, high_lpa = high_lpa, low_lpa
    low_lpa = max(1.0, min(low_lpa, 300.0))
    high_lpa = max(low_lpa, min(high_lpa, 300.0))
    return round(low_lpa, 1), round(high_lpa, 1)


def parse_salary(salary_str: str) -> Tuple[float, float]:
    return parse_salary_to_lpa(salary_str)


def parse_salary_number(salary_str: str, pick: str = "high") -> float:
    low, high = parse_salary(salary_str)
    return high if pick == "high" else low


def format_salary(low_lpa: float, high_lpa: float) -> str:
    if low_lpa <= 0 and high_lpa <= 0:
        return "Not disclosed"
    if low_lpa == high_lpa:
        return f"\u20b9{low_lpa:.1f} LPA"
    return f"\u20b9{low_lpa:.1f} - \u20b9{high_lpa:.1f} LPA"