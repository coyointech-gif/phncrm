"""Indian-numbering Rupees → words. Returns e.g. 'Five Hundred Twenty-Seven Rupees and Fifty Paise Only'."""
from __future__ import annotations

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
         "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _under_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    t, o = divmod(n, 10)
    return _TENS[t] + ("-" + _ONES[o] if o else "")


def _under_thousand(n: int) -> str:
    h, rest = divmod(n, 100)
    parts = []
    if h:
        parts.append(_ONES[h] + " Hundred")
    if rest:
        parts.append(_under_hundred(rest))
    return " ".join(parts)


def integer_to_words(n: int) -> str:
    """Indian system: ... Crore Lakh Thousand Hundred ..."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(integer_to_words(crore) + " Crore")
    if lakh:
        parts.append(_under_hundred(lakh) if lakh < 100 else _under_thousand(lakh))
        parts[-1] += " Lakh"
    if thousand:
        parts.append(_under_thousand(thousand) + " Thousand")
    if n:
        parts.append(_under_thousand(n))
    return " ".join(parts).strip()


def amount_in_words(amount: float, currency: str = "Rupees",
                     subunit: str = "Paise") -> str:
    """E.g., 527.50 → 'Five Hundred Twenty-Seven Rupees and Fifty Paise Only'."""
    sign = "Minus " if amount < 0 else ""
    amount = abs(round(amount, 2))
    rupees = int(amount)
    paise = int(round((amount - rupees) * 100))
    out = sign + integer_to_words(rupees) + " " + currency
    if paise:
        out += " and " + integer_to_words(paise) + " " + subunit
    out += " Only"
    return out
