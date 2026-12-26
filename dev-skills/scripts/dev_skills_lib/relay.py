"""Checks shared by approval relays and limit approvals."""


def has_complete_text(item: dict) -> bool:
    # T3 omits both markers for complete text. An offset alone still means there is more to read.
    return (isinstance(item.get("text"), str) and item.get("textTruncated", False) is False
            and "nextTextOffset" not in item)
