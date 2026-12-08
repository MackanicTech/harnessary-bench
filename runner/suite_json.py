"""Canonical JSON shared with JavaScript's sorted-key JSON.stringify.

Suite evidence is bounded to safe integer inputs. Finite floating observations
use the ECMAScript decimal/exponent thresholds, avoiding Python's 1.0 vs 1 and
1e-06 vs 0.000001 differences when binding a browser-validated receipt.
"""
from decimal import Decimal
import json
import math


def canonical_text(value):
    if value is None or type(value) in (bool, str):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if type(value) is int:
        if abs(value) > 9007199254740991:
            raise ValueError("JSON integer exceeds interoperable safe range")
        return str(value)
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("JSON number must be finite")
        if value == 0:
            return "0"
        raw = repr(value).lower()
        if 1e-6 <= abs(value) < 1e21:
            return format(Decimal(raw), "f").rstrip("0").rstrip(".") if "." in format(Decimal(raw), "f") else format(Decimal(raw), "f")
        if "e" in raw:
            mantissa, exponent = raw.split("e")
            mantissa = mantissa.removesuffix(".0")
            exponent = int(exponent)
            return mantissa+"e"+("+" if exponent >= 0 else "-")+str(abs(exponent))
        return raw
    if isinstance(value, list):
        return "["+",".join(canonical_text(item) for item in value)+"]"
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be", "surrogatepass"))
        return "{"+",".join(canonical_text(key)+":"+canonical_text(value[key]) for key in keys)+"}"
    raise ValueError("Expected JSON value")


def canonical_bytes(value):
    return canonical_text(value).encode("utf-8")
