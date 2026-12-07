"""Resolve report numbers and verify text against the audit's evidence."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
import re

NAME = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
IDENTIFIER = re.compile(
    r"(?<!\w)(?:\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|"
    r"[A-Z][A-Z_-]*\d+(?:[A-Z0-9_-]*[A-Z0-9])?)(?!\w)"
)
EVIDENCE_TOKEN = re.compile(r"(?<![A-Za-z0-9_])E-[a-z0-9_]+-[0-9a-f]{8}(?![A-Za-z0-9_])", re.I)
FACTORY_IDS = {
    "plant": {"PLANT"},
    "line": {"L1", "L2", "L3"},
    "machine": {"M101", "M102", "M201", "M202", "M301", "M302"},
}
VALID_FACTORY_IDS = set().union(*FACTORY_IDS.values())
FACTORY_ENTITY = re.compile(r"(?<!\w)(?i:M|L|PLANT)\d+(?!\w)")
HYPOTHESIS_IDENTIFIER = re.compile(f"{IDENTIFIER.pattern}|{FACTORY_ENTITY.pattern}")
NUMBER = re.compile(
    r"(?<![\w.])[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:[eE][+-]?\d+)?(?!(?:\d|\.\d))|(?<![\w.])[+\-−]?\.\d+(?!(?:\d|\.\d))"
)
DIGIT = re.compile(r"\d")
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
AZ_MONTHS = {
    "yan": 1, "yanvar": 1, "fev": 2, "fevral": 2, "mar": 3, "mart": 3,
    "apr": 4, "aprel": 4, "may": 5, "iyn": 6, "iyun": 6, "iyl": 7, "iyul": 7,
    "avq": 8, "avqust": 8, "sen": 9, "sentyabr": 9, "okt": 10, "oktyabr": 10,
    "noy": 11, "noyabr": 11, "dek": 12, "dekabr": 12,
}
AZ_MONTH_GROUP = "|".join(sorted(AZ_MONTHS, key=len, reverse=True))
AZ_DATE_RANGE = re.compile(
    rf"(?<!\w)(\d{{1,2}})\s*[–—\-]\s*(\d{{1,2}})\s+({AZ_MONTH_GROUP})(?:\w*)(?!\w)", re.I,
)
AZ_DATE_SINGLE = re.compile(
    rf"(?<!\w)(\d{{1,2}})\s+({AZ_MONTH_GROUP})(?:\w*)(?!\w)", re.I,
)
UNITS = {"", "ratio", "%", "pp", "units", "units/run-h", "good/planned-h",
         "min", "min/planned-h", "h", "count", "z"}
DISPLAY_UNITS = {
    "pp": "faiz bəndi", "units": "ədəd", "units/run-h": "ədəd/iş saatı",
    "good/planned-h": "yararlı ədəd/planlı saat", "min": "dəqiqə",
    "min/planned-h": "dəqiqə/planlı saat", "h": "saat", "count": "ədəd",
}


def _decimal(value) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    number = Decimal(str(value))
    return number if number.is_finite() else None


def resolve(evidence: dict, pointer: str):
    """Resolve an RFC 6901 pointer within an evidence result."""
    if pointer in {"", "/result"}:
        return evidence["result"]
    if not pointer.startswith("/"):
        raise ValueError("Expected a JSON pointer into result.")
    if pointer.startswith("/result/"):
        pointer = pointer[len("/result"):]
    value = evidence["result"]
    for part in pointer[1:].split("/"):
        if re.search(r"~(?![01])", part):
            raise ValueError("Invalid JSON pointer escape.")
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict):
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", key):
            value = value[int(key)]
        else:
            raise ValueError("Invalid JSON pointer path.")
    return value


def _walk(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _walk(child)
    elif isinstance(value, (tuple, list)):
        for child in value:
            yield from _walk(child)
    else:
        yield value


def _scope(evidence: dict):
    source = evidence.get("source") or {}
    return (evidence["result"], evidence.get("args"), evidence.get("entities"), source.get("filters"))


def _format_number(value: Decimal, unit: str) -> str:
    if unit in {"%", "pp"}:
        value *= 100
    places = 2 if unit else 4
    with localcontext() as context:
        context.prec = max(28, value.adjusted() + places + 3)
        value = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    displayed = format(value or abs(value), "f").rstrip("0").rstrip(".")
    if unit == "%":
        return displayed + "%"
    if unit in {"", "ratio"}:
        return displayed
    return f"{displayed} {DISPLAY_UNITS.get(unit, unit)}"


def _numeric_leaves(value, pointer: str = "/result"):
    if isinstance(value, dict):
        for key, child in value.items():
            part = str(key).replace("~", "~0").replace("/", "~1")
            yield from _numeric_leaves(child, f"{pointer}/{part}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _numeric_leaves(child, f"{pointer}/{index}")
    elif (number := _decimal(value)) is not None:
        yield pointer, number, isinstance(value, float)


def _evidence_month_days(evidence: dict[str, dict], citations: list[str]) -> set[tuple[int, int]]:
    month_days: set[tuple[int, int]] = set()
    for citation in citations:
        for scope in _scope(evidence[citation]):
            for item in _walk(scope):
                if isinstance(item, str):
                    for match in ISO_DATE.finditer(item):
                        month_days.add((int(match[2]), int(match[3])))
    return month_days


def _mask_az_dates(masked: str, month_days: set[tuple[int, int]]) -> str:
    if not month_days:
        return masked

    def replace_range(match: re.Match) -> str:
        month = AZ_MONTHS.get(match[3].casefold())
        if month is not None and (month, int(match[1])) in month_days and (month, int(match[2])) in month_days:
            return " " * len(match[0])
        return match[0]

    def replace_single(match: re.Match) -> str:
        month = AZ_MONTHS.get(match[2].casefold())
        if month is not None and (month, int(match[1])) in month_days:
            return " " * len(match[0])
        return match[0]

    masked = AZ_DATE_RANGE.sub(replace_range, masked)
    return AZ_DATE_SINGLE.sub(replace_single, masked)


@dataclass
class Verifier:
    evidence: dict[str, dict]
    numbers: dict[str, dict] = field(default_factory=dict)
    claims_checked: int = 0
    digits_checked: int = 0
    failed: list[str] = field(default_factory=list)

    def fail(self, field: str, reason: str) -> None:
        self.failed.append(f"{field} — {reason}")

    def claims(self, field: str, claims, *, required: bool = False) -> list[str] | None:
        if not isinstance(claims, list) or (required and not claims):
            self.fail(field, "Evidence citations are missing or invalid.")
            return None
        valid: list[str] = []
        had_invalid = False
        for raw in claims:
            self.claims_checked += 1
            resolved = self.evidence_keys(raw)
            if not resolved:
                self.fail(field, "An evidence citation is outside this audit.")
                had_invalid = True
                continue
            for item in resolved:
                if item not in valid:
                    valid.append(item)
        if had_invalid and not valid:
            return None
        if required and not valid:
            self.fail(field, "Evidence citations are missing or invalid.")
            return None
        return valid

    def evidence_keys(self, key) -> list[str]:
        """Resolve one citation string to canonical evidence ID(s) in this audit."""
        single = self.evidence_key(key)
        if single is not None:
            return [single]
        if not isinstance(key, str):
            return []
        found: list[str] = []
        for match in EVIDENCE_TOKEN.finditer(key):
            resolved = self.evidence_key(match[0])
            if resolved is not None and resolved not in found:
                found.append(resolved)
        return found

    def evidence_key(self, key) -> str | None:
        if not isinstance(key, str):
            return None
        citation = key.strip().strip("`[]()\"'").strip()
        # A citation can name a value within the evidence (e.g. E-tool-hash#/result/x
        # or E-tool-hash: note). Store the canonical object ID for evidence lookup.
        citation = re.split(r"[#:]\s*(?=/)", citation, maxsplit=1)[0].rstrip()
        citation = re.split(r"(?<=[0-9a-f]{8})(?:[:\s/]|$)", citation, maxsplit=1, flags=re.I)[0].strip()
        folded = citation.casefold()
        matches = [item for item in self.evidence if item.casefold() == folded]
        if matches:
            return matches[0]
        if re.fullmatch(r"(?:[a-z0-9_]+-)?[0-9a-f]{8}", folded):
            matches = [
                item for item in self.evidence
                if folded in {item[2:].casefold(), item.rsplit("-", 1)[-1].casefold()}
            ]
            if len(matches) == 1:
                return matches[0]
        return None

    def bind(self, name, evidence_id, pointer, unit) -> bool:
        field = f"numbers.{name}" if isinstance(name, str) else "numbers"
        if (
            not isinstance(name, str) or not NAME.fullmatch(name) or name in self.numbers
            or not isinstance(evidence_id, str) or not isinstance(pointer, str)
            or not isinstance(unit, str) or unit not in UNITS
        ):
            self.fail(field, "Invalid name, evidence reference, pointer or unit.")
            return False
        self.claims_checked += 1
        evidence_id = self.evidence_key(evidence_id)
        if evidence_id is None:
            self.fail(field, "An evidence citation is outside this audit.")
            return False
        try:
            value = resolve(self.evidence[evidence_id], pointer)
            number = _decimal(value)
            if number is None:
                raise ValueError
        except (IndexError, KeyError, ValueError):
            self.fail(field, "Pointer does not resolve to a finite numeric value.")
            return False
        if unit in {"%", "pp"} and abs(number) > Decimal("1.5"):
            self.fail(field, "The selected evidence value cannot be displayed as a fraction.")
            return False
        self.numbers[name] = {
            "value": value,
            "unit": unit,
            "evidence_id": evidence_id,
            "pointer": pointer if pointer == "/result" or pointer.startswith("/result/") else "/result" + pointer,
        }
        return True

    def headline_text(self, field: str, text, *, max_length: int = 80) -> str | None:
        """Verify a short CEO headline: no numeric metrics/digits beyond known entity IDs."""
        if not isinstance(text, str) or not text.strip():
            self.fail(field, "Headline text is missing.")
            return None
        cleaned = " ".join(text.strip().split())
        if len(cleaned) > max_length:
            self.fail(field, f"Headline exceeds {max_length} characters.")
            return None
        stripped = FACTORY_ENTITY.sub(
            lambda m: " " * len(m[0]) if m[0].upper() in VALID_FACTORY_IDS else m[0],
            cleaned,
        )
        if DIGIT.search(stripped):
            self.fail(field, "Headline must not contain numeric digits.")
            return None
        return cleaned

    def text(self, field: str, text, claims: list[str], *, hypothesis: bool = False) -> str | None:
        if not isinstance(text, str) or not text.strip():
            self.fail(field, "Report text is missing.")
            return None
        failure_count = len(self.failed)
        replacements = []
        numeric_references = []
        active_claims = list(claims)

        for match in PLACEHOLDER.finditer(text):
            number = self.numbers.get(match[1])
            if number is None or number["evidence_id"] not in self.evidence:
                self.fail(field, "A number placeholder is missing a bound and cited evidence pointer.")
                continue
            if number["evidence_id"] not in active_claims:
                self.fail(field, "A number placeholder is missing a bound and cited evidence pointer.")
                continue
            rendered = _format_number(_decimal(number["value"]), number["unit"])
            self.digits_checked += len(DIGIT.findall(rendered))
            replacements.append((*match.span(), rendered))

        # Mask placeholders, identifiers, and valid Azerbaijani dates before testing bare digits.
        masked = PLACEHOLDER.sub(lambda match: " " * len(match[0]), text)
        identifier_pattern = HYPOTHESIS_IDENTIFIER if hypothesis else IDENTIFIER
        matches = list(identifier_pattern.finditer(masked))
        if hypothesis:
            for match in FACTORY_ENTITY.finditer(masked):
                entity = match[0].upper()
                if entity not in VALID_FACTORY_IDS:
                    self.fail(field, f"Unknown factory entity ID {match[0]}.")
        elif matches:
            identifiers = {
                match[0] for citation in active_claims for scope in _scope(self.evidence[citation])
                for item in _walk(scope) if isinstance(item, str) for match in IDENTIFIER.finditer(item)
            }
            for match in matches:
                if match[0] not in identifiers:
                    self.fail(field, "An identifier or date does not appear in the cited evidence.")
        self.digits_checked += sum(len(DIGIT.findall(match[0])) for match in matches)
        masked = identifier_pattern.sub(lambda match: " " * len(match[0]), masked)
        if active_claims:
            masked = _mask_az_dates(masked, _evidence_month_days(self.evidence, active_claims))

        literals = list(NUMBER.finditer(masked))
        values = [
            (citation, pointer, value, is_float)
            for citation in active_claims
            for pointer, value, is_float in _numeric_leaves(self.evidence[citation]["result"])
        ] if literals else []
        for match in literals:
            self.digits_checked += len(DIGIT.findall(match[0]))
            suffix = masked[match.end():].lstrip()
            unit = ""
            if re.match(r"pp\b|f\.?b\.?(?!\w)|percentage points?\b|faiz bənd\w*", suffix, re.I):
                unit = "pp"
            elif re.match(r"%|percent\b|faiz\w*", suffix, re.I):
                unit = "%"
            grounded = self._ground_literal(match[0], values, unit)
            if grounded is None:
                self.fail(field, "A numeric literal does not match the cited evidence at its displayed precision.")
                continue
            rendered, citation, pointer, resolved_unit = grounded
            replacements.append((*match.span(), rendered))
            numeric_references.append((citation, pointer, resolved_unit))

        if DIGIT.search(NUMBER.sub("", masked)) or "{{" in masked or "}}" in masked:
            self.fail(field, "Report text has an unverified digit or malformed placeholder.")
        if len(self.failed) != failure_count:
            return None
        for citation, pointer, unit in numeric_references:
            if any((item["evidence_id"], item["pointer"], item["unit"]) == (citation, pointer, unit)
                   for item in self.numbers.values()):
                continue
            index = len(self.numbers) + 1
            while f"verified_literal_{index}" in self.numbers:
                index += 1
            self.bind(f"verified_literal_{index}", citation, pointer, unit)
        for start, end, replacement in sorted(replacements, reverse=True):
            text = text[:start] + replacement + text[end:]
        return text.strip()

    @staticmethod
    def _matches_precision(scaled: Decimal, target: Decimal, resolution: Decimal) -> Decimal | None:
        gap = abs(scaled - target)
        if gap > resolution:
            return None
        for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN):
            if scaled.quantize(resolution, rounding=mode) == target:
                return gap
        return None

    @classmethod
    def _ground_literal(
        cls, literal: str, values: list[tuple[str, str, Decimal, bool]], unit: str,
    ) -> tuple[str, str, str, str] | None:
        normalized = literal.replace(",", "").replace("−", "-")
        has_sign = normalized.startswith(("+", "-"))
        try:
            target = Decimal(normalized)
        except InvalidOperation:
            return None
        exponent = target.as_tuple().exponent
        if not -12 <= exponent <= 12 or abs(target) > Decimal("1e50"):
            return None
        with localcontext() as context:
            context.prec = 70
            resolution = Decimal(1).scaleb(exponent)
            matches: list[tuple[int, Decimal, str, str, Decimal, str]] = []
            for citation, pointer, value, is_float in values:
                candidates: list[tuple[int, Decimal, str]] = []
                if unit:
                    if abs(value) <= Decimal("1.5"):
                        candidates.append((0, value * 100, unit))
                    # Also allow values already stored in percent/pp if within precision.
                    candidates.append((2, value, ""))
                else:
                    candidates.append((0, value, ""))
                    # Allow percent/pp display conversion for non-integer fractional metrics
                    # (e.g., "1.49-3.77%" where the first number lacks a trailing "%").
                    if is_float and abs(value) < Decimal("1.5") and value != int(value):
                        candidates.append((1, value * 100, "%"))
                for priority, scaled, resolved_unit in candidates:
                    gap = cls._matches_precision(scaled, target, resolution)
                    if gap is not None:
                        matches.append((priority, gap, citation, pointer, target, resolved_unit))
                    elif not has_sign and target > 0 and scaled < 0:
                        # Allow unsigned magnitude for negative deltas (e.g., "4.08 faiz bəndi azalıb").
                        abs_gap = cls._matches_precision(abs(scaled), target, resolution)
                        if abs_gap is not None:
                            matches.append((priority + 1, abs_gap, citation, pointer, target, resolved_unit))
            if matches:
                _, _, citation, pointer, rounded, resolved_unit = min(
                    matches, key=lambda match: (match[0], match[1]),
                )
                sign = "+" if literal.startswith("+") else ""
                if "e" in literal.lower():
                    return sign + str(rounded), citation, pointer, resolved_unit
                grouping = "," if "," in literal else ""
                return sign + format(rounded, f"{grouping}.{max(0, -exponent)}f"), citation, pointer, resolved_unit
        return None

    def summary(self) -> dict:
        return {
            "claims_checked": self.claims_checked,
            "digits_checked": self.digits_checked,
            "failed": self.failed,
        }
