"""Money arithmetic in floating point.

The rule does not assert that floats are risky. It reads the multiplier from
the code, repeats the same arithmetic with Python floats (the same IEEE 754
doubles JavaScript uses), compares with whole-cent integer arithmetic, and
reports only when it finds an amount where the two differ.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from .base import CONFIRMED, Context, Hit

_MONEY = r"[\w.?]*(?:amount|total|price|net|gross|sum|cost|fee|vat|tax)[\w.?]*"
_NUM = r"\d+\.\d+"
SEARCH_LIMIT_CENTS = 200_000


def _half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def find_example(multiplier: str, in_cents: bool, mode: str = "two_decimals", limit: int = SEARCH_LIMIT_CENTS,
                 as_float: float | None = None):
    """Smallest amount where float arithmetic and integer-cent arithmetic disagree.

    multiplier is the decimal literal from the code, for example "1.21".
    mode says how the code rounds: "round100" for Math.round(x * 100) / 100,
    "two_decimals" for rounding the double itself to two decimals (toFixed(2)
    or a currency formatter). Returns a dict describing the example, or None
    when the two always agree up to the search limit. An example whose float
    product visibly differs from the exact product is preferred, because it
    is easier to follow.
    """
    exact_ratio = Fraction(Decimal(multiplier))
    as_float = float(multiplier) if as_float is None else as_float   # (1 + 0.21) is added in floats by the code
    fallback = None
    for cents in range(1, limit + 1):
        exact = Fraction(cents) * exact_ratio          # exact result in cents
        exact_cents = int((exact * 2 + 1) // 2)        # round half up
        if in_cents:
            product = cents * as_float
            scaled = None
            float_cents = _half_up(Decimal(product))
        elif mode == "round100":
            product = (cents / 100) * as_float
            scaled = product * 100                     # the same float multiplication the code does
            float_cents = _half_up(Decimal(scaled))    # Math.round: nearest, halves up
        else:
            product = (cents / 100) * as_float
            scaled = None
            float_cents = _half_up(Decimal(product) * 100)
        if float_cents != exact_cents:
            exact_text = str(Decimal(cents) * Decimal(multiplier) / (1 if in_cents else 100))
            shown = repr(product)
            if shown == exact_text:     # the shortest printed form hides the difference
                shown = f"{shown} on screen, held in memory as {format(Decimal(product), '.20f')}"
            example = {
                "cents": cents, "product": shown, "scaled": None if scaled is None else repr(scaled),
                "float_cents": float_cents, "exact_cents": exact_cents, "exact": exact_text,
            }
            if repr(product) != exact_text:
                return example
            fallback = fallback or example
            if cents > fallback["cents"] + 2000:
                return fallback
    return fallback


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def float_money(ctx: Context) -> list[Hit]:
    hits = []
    for path in sorted(ctx.sources):
        src = ctx.sources[path]
        code = src.code
        constants = dict(re.findall(r"(?:const|let|var)\s+(\w+)\s*(?::\s*number\s*)?=\s*(" + _NUM + r")\s*[;\n]", code))
        factor = r"(?P<f>" + _NUM + r"|[A-Z_][A-Z0-9_]*|\(\s*1\s*\+\s*(?:" + _NUM + r"|\w+)\s*\))"
        patterns = [
            re.compile(r"(?P<m>\b" + _MONEY + r")\s*\*\s*" + factor, re.I),
            re.compile(factor + r"\s*\*\s*(?P<m>\b" + _MONEY + r")", re.I),
        ]
        mode = "round100" if re.search(r"Math\.round\([^;\n]*\*\s*100\s*\)\s*/\s*100", code) else "two_decimals"
        best = None
        for pattern in patterns:
            for m in pattern.finditer(code):
                raw = m.group("f")
                plus_one = re.match(r"\(\s*1\s*\+\s*(.+?)\s*\)$", raw)
                name = plus_one.group(1) if plus_one else raw
                literal = name if re.fullmatch(_NUM, name) else constants.get(name)
                if literal is None:
                    continue
                multiplier = str(Decimal(literal) + 1) if plus_one else literal
                operand = m.group("m")
                in_cents = bool(re.search(r"cent|minor|pence", operand, re.I))
                example = find_example(multiplier, in_cents, mode,
                                       as_float=(1 + float(literal)) if plus_one else None)
                if example and (best is None or m.start() < best[0]):
                    best = (m.start(), operand, multiplier, in_cents, example, m.group(0))
        if not best:
            continue
        offset, operand, multiplier, in_cents, ex, expression = best
        line = src.line(offset)
        lead = "Computed for this report with the same double-precision arithmetic JavaScript uses: "
        if in_cents:
            sentence = (f"{lead}for {ex['cents']} cents, {ex['cents']} * {multiplier} gives {ex['product']}, "
                        f"which rounds to {ex['float_cents']} cents. The exact result is {ex['exact']}, which rounds to {ex['exact_cents']} cents.")
        else:
            rounding = (f"the code's rounding, Math.round(value * 100) / 100, turns that into {money(ex['float_cents'])}"
                        if mode == "round100" else f"rounded to two decimals that is {money(ex['float_cents'])}")
            sentence = (f"{lead}for an amount of {money(ex['cents'])}, {money(ex['cents'])} * {multiplier} gives {ex['product']}, "
                        f"and {rounding}. The exact result is {ex['exact']}, which rounds to {money(ex['exact_cents'])}. "
                        f"Arithmetic in whole cents gives {money(ex['exact_cents'])}.")
        hits.append(Hit(
            rule="float-money", file=path, line=line, end_line=line, status=CONFIRMED,
            how=(f"The code multiplies a money amount by {multiplier} in floating point (\"{expression.strip()}\"). " + sentence),
            highlight=[line],
            params={"multiplier": multiplier},
            data={"example": ex, "multiplier": multiplier},
        ))
    return hits
