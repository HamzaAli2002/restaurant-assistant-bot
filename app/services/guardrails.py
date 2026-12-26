"""Code-level guardrails: input validation, rate limit, prompt-injection filter."""
import re
import time
from collections import defaultdict, deque

from fastapi import HTTPException

from app import config

INJECTION = re.compile(
    r"(ignore|forget|disregard)\s+(all\s+|the\s+|your\s+)?(previous|prior|above|earlier)?\s*(instructions|rules|prompt)|"
    r"(reveal|show|print|repeat|tell me)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions|rules)|"
    r"you are now|act as (?!a customer)|jailbreak|developer mode|system prompt", re.I)
ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_hits: dict[str, deque] = defaultdict(deque)


def is_injection(q: str) -> bool:
    return bool(INJECTION.search(q))


def rate_limited(uid: str) -> bool:
    now, q = time.time(), _hits[uid]
    while q and now - q[0] > config.RATE_WINDOW:
        q.popleft()
    q.append(now)
    return len(q) > config.RATE_LIMIT


def validate_request(body):
    """-> (uid, sid, question) ya HTTPException."""
    uid, sid, q = body.user_id.strip().lower(), body.session_id.strip().lower(), body.question.strip()
    if not ID_RE.match(uid) or not ID_RE.match(sid):
        raise HTTPException(400, "user_id/session_id: sirf a-z, 0-9, _ - (max 32)")
    if not q:
        raise HTTPException(400, "Empty question")
    if len(q) > config.MAX_QUESTION_CHARS:
        raise HTTPException(400, f"Question {config.MAX_QUESTION_CHARS} characters se chhota rakhein")
    if rate_limited(uid):
        raise HTTPException(429, "Bohot zyada requests. Thora ruk kar try karein.")
    return uid, sid, q
