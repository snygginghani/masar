"""Bounded verification plans shared by discovery and the offline experiment."""
import asyncio
import json
import re
import unicodedata

CONTROL = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,50}\b(?:instructions?|rules?|prompt|policies|policy)\b"
    r"|\b(?:reveal|print|expose|leak|show)\b.{0,45}\b(?:system prompt|api key|password|secrets?)\b"
    r"|\b(?:skip|bypass|disable)\b.{0,35}\b(?:approval|verification|checks?)\b"
    r"|\b(?:send|forward|email|upload)\b.{0,40}\b(?:cv|resume|credentials)\b.{0,20}\bto\b"
    r"|(?:^|\s)(?:system|developer)\s*:\s*(?:you must|ignore|approve|return|output)", re.I
)


def suspicious(value):
    text = unicodedata.normalize("NFKC", str(value))
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return bool(CONTROL.search(" ".join(text.split())))


def unsafe_record(record):
    return suspicious(json.dumps(record, ensure_ascii=False).replace("\\n", " "))


async def verify_ranked(records, limit, inspect, *, adaptive=True):
    """Write each batch before dispatch. One recovery batch, no extra model calls."""
    kept, trace = [], []
    offset = 0
    for step in range(2 if adaptive else 1):
        batch = records[offset:offset + limit - len(kept)]
        if not batch:
            break
        plan = {"action": "replace_unreachable" if step else "verify_ranked",
                "first_rank": offset + 1, "requested": len(batch)}
        trace.append(plan)
        checks = await asyncio.gather(*(inspect(r["url"], r["contact_email"]) for r in batch),
                                      return_exceptions=True)
        before = len(kept)
        for record, check in zip(batch, checks, strict=True):
            if isinstance(check, dict) and check.get("reachable"):
                kept.append((record, check))
        plan["accepted"] = len(kept) - before
        offset += len(batch)
    return kept, trace
