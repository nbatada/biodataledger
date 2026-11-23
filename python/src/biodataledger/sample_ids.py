"""Read-only comparison of explicitly supplied sample or library identifiers."""


def _side(values):
    if values is None:
        return None, [], []
    if not isinstance(values, list):
        return None, [], [0]
    invalid = [index + 1 for index, value in enumerate(values)
               if not isinstance(value, str) or not value or value[0] in " \t\r\n" or value[-1] in " \t\r\n"]
    if invalid:
        return None, [], invalid
    duplicates, seen, duplicate_seen = [], set(), set()
    for value in values:
        if value in seen and value not in duplicate_seen:
            duplicates.append(value)
            duplicate_seen.add(value)
        seen.add(value)
    return list(values), duplicates, []


def compare_sample_ids(expected_ids, observed_ids):
    """Compare two supplied identifier lists without reading or changing a project."""
    expected, expected_duplicates, expected_invalid = _side(expected_ids)
    observed, observed_duplicates, observed_invalid = _side(observed_ids)
    report = {
        "status": "UNKNOWN",
        "expected_count": None if expected is None else len(expected),
        "observed_count": None if observed is None else len(observed),
        "missing_ids": None,
        "extra_ids": None,
        "missing_count": None,
        "extra_count": None,
        "duplicate_expected_ids": expected_duplicates,
        "duplicate_observed_ids": observed_duplicates,
        "invalid_expected_positions": expected_invalid,
        "invalid_observed_positions": observed_invalid,
        "unknown": [],
        "claim_scope": "Explicit identifier-list comparison only; not scientific validity or approval.",
    }
    if expected_ids is None:
        report["unknown"].append("expected_ids_absent")
    if observed_ids is None:
        report["unknown"].append("observed_ids_absent")
    if report["unknown"]:
        return report
    if expected_invalid or observed_invalid or expected_duplicates or observed_duplicates:
        report["status"] = "INVALID"
        return report
    expected_set, observed_set = set(expected), set(observed)
    report["missing_ids"] = [value for value in expected if value not in observed_set]
    report["extra_ids"] = [value for value in observed if value not in expected_set]
    report["missing_count"] = len(report["missing_ids"])
    report["extra_count"] = len(report["extra_ids"])
    report["status"] = "MATCH" if not report["missing_ids"] and not report["extra_ids"] else "MISMATCH"
    return report
