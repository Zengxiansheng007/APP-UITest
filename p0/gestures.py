"""Summarize independently aligned contacts, without sending input to a device."""
from math import hypot

from .alignment import align


def contact_groups(contacts):
    group = []
    end = None
    for contact in sorted(contacts, key=lambda c: c["start_ms"]):
        if group and contact["start_ms"] >= end:
            yield group
            group = []
        group.append(contact)
        end = max(c["end_ms"] for c in group)
    if group:
        yield group


def summarize(group, checks, slop):
    first = group[0]
    ids = [c["event_id"] for c in group]
    points = first["points"]
    check = checks.get(ids[0], {}) if len(group) == 1 else {}
    start, end = first["video_interval_ms"][0], max(c["video_interval_ms"][1] for c in group)
    result = dict(event_ids=ids, contacts=group, video_interval_ms=[start,end], direction=None,
                  status="identified" if check else "needs_review", target=check.get("label"),
                  control=check.get("control"), observation=check.get("reaction"))
    if len(group) > 1:
        result["kind"] = "multi_touch"
        return result
    if first.get("partial_points"):
        return dict(result, kind="unknown", status="needs_review", reason=first["review_reason"])
    x, y = points[0]["x"], points[0]["y"]
    travel = max(hypot(p["x"]-x, p["y"]-y) for p in points)
    if travel > slop:
        result["kind"] = "swipe"
        dx, dy = points[-1]["x"]-x, points[-1]["y"]-y
        if hypot(dx, dy) <= slop:
            result["direction"] = "return"
        elif abs(dx) >= abs(dy):
            result["direction"] = "right" if dx > 0 else "left"
        else:
            result["direction"] = "down" if dy > 0 else "up"
    elif first["end_ms"] - first["start_ms"] >= 500:
        result["kind"] = "long_press"
    else:
        result["kind"] = "tap"
    return result


def gestures(request, *, inspect_unmapped=False):
    result = align(request, inspect_unmapped=inspect_unmapped)
    checks = {c["event_id"]: c for c in result["checks"] if c["passed"]}
    # Use video-relative jitter tolerance so resizing a recording preserves its gestures.
    slop = max(2, min(result["video_size"])*0.03)
    business = [c for c in result["contacts"] if not c["calibration"]]
    result["gestures"] = [summarize(group, checks, slop) for group in contact_groups(business)] if result["verified"] else []
    return result
