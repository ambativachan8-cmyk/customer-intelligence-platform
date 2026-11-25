"""Conversation signals: theme, sentiment, escalation risk, churn risk, feature requests.

Deterministic and explainable, adapted from the Transcript Intelligence signal model to
e-commerce operations. Every score returns the terms that produced it, so a reviewer can
see why a conversation was flagged.
"""
from __future__ import annotations

import re
from typing import Any

THEMES: dict[str, list[str]] = {
    "refund_return": ["refund", "return", "money back", "exchange", "send it back", "cancel the order"],
    "delivery_logistics": ["delivery", "delivered", "courier", "late", "delay", "tracking", "not received",
                           "missing", "package", "shipment", "dispatch"],
    "product_quality": ["damaged", "broken", "defect", "not working", "faulty", "cracked", "stopped working",
                        "poor quality", "torn", "scratched"],
    "payment_billing": ["charged", "payment", "double charged", "charged twice", "upi", "invoice", "billing",
                        "not credited", "deducted", "card was"],
    "account_technical": ["app", "login", "log in", "password", "otp", "crash", "error", "website",
                          "checkout", "bug", "page"],
    "feedback_feature": ["wish", "would be great", "please add", "feature", "suggestion", "would love"],
}

POSITIVE = ["thanks", "thank you", "great", "happy", "love", "appreciate", "quick", "helpful", "resolved",
            "perfect", "good"]
NEGATIVE = ["angry", "worst", "terrible", "frustrated", "disappointed", "unacceptable", "useless", "ridiculous",
            "horrible", "upset", "annoyed", "bad", "poor", "never again", "waste", "fraud", "cheated"]
ESCALATION = ["manager", "escalate", "legal", "lawyer", "consumer court", "complaint", "social media",
              "twitter", "chargeback", "third time", "again and again", "still not", "no one is helping",
              "unacceptable"]
CHURN = ["cancel my account", "delete my account", "never buy", "never order", "switching to", "uninstall",
         "last time", "other app", "another site", "going elsewhere", "lost a customer"]
FEATURE = ["please add", "would be great", "wish you", "would love", "feature", "suggestion", "option to"]

_WORD = re.compile(r"[a-z0-9']+")


def _hits(text: str, terms: list[str]) -> list[str]:
    return [t for t in terms if t in text]


def sentiment(text: str) -> tuple[float, list[str], list[str]]:
    """Lexical sentiment in [-1, 1] with the words that drove it."""
    low = text.lower()
    pos, neg = _hits(low, POSITIVE), _hits(low, NEGATIVE)
    words = max(len(_WORD.findall(low)), 1)
    raw = (len(pos) - 1.5 * len(neg)) / max(3.0, words / 12)
    if "!" in text and neg:
        raw -= 0.15
    return max(-1.0, min(1.0, round(raw, 3))), pos, neg


def analyze(text: str, tier: str | None = None) -> dict[str, Any]:
    """Score one customer conversation (customer turns joined)."""
    low = text.lower()
    theme_hits = {name: _hits(low, terms) for name, terms in THEMES.items()}
    ranked = sorted(theme_hits.items(), key=lambda kv: len(kv[1]), reverse=True)
    primary = ranked[0][0] if ranked[0][1] else "general_inquiry"
    secondary = [name for name, hits in ranked[1:] if hits]

    score, pos, neg = sentiment(text)
    esc_terms = _hits(low, ESCALATION)
    esc = len(esc_terms) * 2 + (2 if score <= -0.4 else 1 if score < 0 else 0)
    churn_terms = _hits(low, CHURN)
    churn = len(churn_terms) * 3 + (1 if score <= -0.4 else 0) + (1 if tier == "premium" and churn_terms else 0)
    feature_terms = _hits(low, FEATURE)

    def level(v: int, high: int = 5) -> str:
        return "high" if v >= high else "medium" if v >= 2 else "low"

    return {
        "primary_theme": primary,
        "secondary_themes": secondary,
        "theme_evidence": {k: v for k, v in theme_hits.items() if v},
        "sentiment": score,
        "sentiment_label": "negative" if score < -0.15 else "positive" if score > 0.15 else "neutral",
        "sentiment_evidence": {"positive": pos, "negative": neg},
        "escalation_risk": {"score": esc, "level": level(esc, high=4), "evidence": esc_terms},
        "churn_risk": {"score": churn, "level": level(churn), "evidence": churn_terms},
        "feature_request": {"detected": bool(feature_terms), "evidence": feature_terms},
    }
