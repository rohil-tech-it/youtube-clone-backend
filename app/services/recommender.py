"""Simplified two-stage recommender: candidate generation -> ranking."""
import math
import random
from collections import defaultdict
from datetime import datetime, timezone

HALF_LIFE_HOURS = 72          # freshness halves every 3 days ("example age")
HISTORY_HALF_LIFE_DAYS = 14   # old watch history matters less


def smoothed(successes: float, trials: float, prior: float, weight: float) -> float:
    """Bayesian smoothing, so a video with 3 impressions does not get CTR = 100%."""
    return (successes + prior * weight) / (trials + weight)


def freshness(created_at: datetime) -> float:
    age_h = max((datetime.now(timezone.utc) - created_at).total_seconds() / 3600, 0)
    return 0.5 ** (age_h / HALF_LIFE_HOURS)


def build_profile(history: list[dict]) -> dict:
    """history item: {category, channel_id, percent_viewed, liked, age_days}"""
    cat, chan = defaultdict(float), defaultdict(float)
    for h in history:
        pct = h.get("percent_viewed", 0)
        w = pct if pct >= 0.10 else -0.3          # quick exit = "ignored / dismissed"
        if h.get("liked"):
            w += 0.5
        w *= 0.5 ** (h.get("age_days", 0) / HISTORY_HALF_LIFE_DAYS)
        cat[h.get("category")] += w
        chan[h.get("channel_id")] += w

    def norm(d):
        m = max((abs(x) for x in d.values()), default=0)
        return {k: max(x / m, 0) for k, x in d.items()} if m else {}

    return {"category": norm(cat), "channel": norm(chan)}


def _affinity(v, profile):
    return (0.6 * profile["category"].get(v.get("category"), 0)
            + 0.4 * profile["channel"].get(v.get("channel_id"), 0))


def rank(candidates, profile, subscribed, seen_counts, context=None):
    """Home feed. Pass `context` (the current video) for Watch Next."""
    if not candidates:
        return []

    raw = []
    for v in candidates:
        ctr = smoothed(v.get("clicks", 0), v.get("impressions", 0), 0.05, 50)
        pct = smoothed(v.get("watch_pct_sum", 0), v.get("watch_count", 0), 0.40, 20)
        likes, dislikes = v.get("likes", 0), v.get("dislikes", 0)
        sat = smoothed(likes, likes + dislikes, 0.8, 10)
        raw.append((v, ctr, pct, sat))
    max_wq = max(ctr * pct for _, ctr, pct, _ in raw) or 1.0

    scored = []
    for v, ctr, pct, sat in raw:
        wq = (ctr * pct) / max_wq     # expected watch per impression, not CTR alone
        sub = 1.0 if v.get("channel_id") in subscribed else 0.0
        score = (0.30 * wq + 0.30 * _affinity(v, profile) + 0.15 * sat
                 + 0.15 * freshness(v["created_at"]) + 0.10 * sub)
        if context:                    # Watch Next: current video is the main signal
            if v.get("channel_id") == context.get("channel_id"):
                score += 0.25
            if v.get("category") == context.get("category"):
                score += 0.20
        if ctr > 0.15 and pct < 0.20:  # high clicks + low watch = clickbait pattern
            score *= 0.6
        score /= 1 + 0.5 * seen_counts.get(v["id"], 0)   # recommendation fatigue
        scored.append((score, v))

    scored.sort(key=lambda t: t[0], reverse=True)
    return [v for _, v in scored]


def diversify(videos, max_run=2):
    """Avoid more than `max_run` videos in a row from the same channel."""
    out, rest = [], list(videos)
    while rest:
        pick = next((v for v in rest
                     if len(out) < max_run
                     or any(o.get("channel_id") != v.get("channel_id")
                            for o in out[-max_run:])), rest[0])
        out.append(pick)
        rest.remove(pick)
    return out


def add_exploration(ranked, new_pool, every=5):
    """New videos get a small test audience, so one weak video never kills a channel."""
    ids = {v["id"] for v in ranked}
    pool = [v for v in new_pool if v["id"] not in ids]
    random.shuffle(pool)
    out, pos = list(ranked), every - 1
    for v in pool:
        if pos > len(out):
            break
        out.insert(pos, v)
        pos += every
    return out


def rank_shorts(candidates, profile, seen_counts):
    """Separate system: swipe-away, % viewed, likes (Shorts never affect long-form ranking)."""
    scored = []
    for v in candidates:
        viewed_rate = smoothed(v.get("shorts_viewed", 0), v.get("impressions", 0), 0.6, 30)
        avg_pct = smoothed(v.get("watch_pct_sum", 0), v.get("watch_count", 0), 0.5, 20)
        like_rate = smoothed(v.get("likes", 0), v.get("watch_count", 0), 0.03, 50)
        score = (0.35 * avg_pct + 0.25 * viewed_rate
                 + 0.15 * min(like_rate / 0.10, 1.0)
                 + 0.15 * _affinity(v, profile)
                 + 0.10 * freshness(v["created_at"]))
        score /= 1 + 0.5 * seen_counts.get(v["id"], 0)
        scored.append((score, v))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [v for _, v in scored]


def score_search(v, query: str) -> float:
    """Relevance + engagement + quality. Never any paid boost."""
    terms = [t for t in query.lower().split() if t]
    if not terms:
        return 0.0

    def hit(text):
        t = (text or "").lower()
        return sum(1 for w in terms if w in t) / len(terms)

    relevance = (3 * hit(v.get("title")) + 2 * hit(" ".join(v.get("tags", [])))
                 + 1.5 * hit(v.get("channel_name")) + hit(v.get("description"))) / 7.5
    if relevance == 0:
        return 0.0

    ctr = smoothed(v.get("clicks", 0), v.get("impressions", 0), 0.05, 50)
    pct = smoothed(v.get("watch_pct_sum", 0), v.get("watch_count", 0), 0.40, 20)
    engagement = 0.7 * pct + 0.3 * min(ctr / 0.20, 1.0)

    quality = (0.5 * (1 if v.get("channel_verified") else 0)
               + 0.5 * min(math.log10(1 + v.get("channel_subscribers", 0)) / 5, 1.0)
               - 0.2 * min(v.get("report_count", 0), 5) / 5)
    score = 0.55 * relevance + 0.30 * engagement + 0.15 * max(quality, 0)
    if v.get("category") in ("Music", "Entertainment"):   # freshness matters here
        score += 0.10 * freshness(v["created_at"])
    return score