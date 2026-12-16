from detect import detect, normalize, rules_only


def validate(safe_text, mapping):
    norm_safe = normalize(safe_text)
    for original in mapping.values():
        if normalize(original) in norm_safe:
            return False, "original value still present"
    with rules_only():                # rules only: models guess, and what they found is already in the mapping
        leftover = detect(safe_text)
    if leftover:
        return False, "sensitive pattern still present"
    return True, "ok"