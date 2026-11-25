"""Deterministic synthetic customer conversations for demos and tests.

All names, emails, phone numbers and messages are invented. Conversations link to the
seeded mock CRM customers and orders so policy decisions run on real records.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

# (customer_id, order_id or None, channel, hours_ago, customer turns)
_SCRIPTS: list[tuple[str, str | None, str, int, list[str]]] = [
    ("CUST-001", "ORD-1001", "chat", 2, ["Hi, I want to return my wireless headphones, they are unused and still sealed.",
                                         "Can I get a refund to my card please? Thanks!"]),
    ("CUST-002", "ORD-1003", "email", 30, ["My smartwatch is not working properly, I used it for a month. I want a refund.",
                                           "This is disappointed service honestly."]),
    ("CUST-003", "ORD-1004", "chat", 50, ["I would like to return the cookware set and get my money back."]),
    ("CUST-004", "ORD-1005", "chat", 6, ["I wore the running shoes twice and they hurt. Can I return them for a refund?"]),
    ("CUST-005", "ORD-1006", "email", 1, ["The ceramic dinner set arrived damaged, two plates are cracked.",
                                          "I have uploaded photos. Please refund."]),
    ("CUST-006", "ORD-1007", "call", 5, ["The table lamp arrived broken, the base is cracked.",
                                         "I threw away the box so I don't have photos. I'm really frustrated."]),
    ("CUST-007", "ORD-1008", "chat", 12, ["I want a refund for the clearance jacket, it does not fit."]),
    ("CUST-008", "ORD-1009", "email", 3, ["I'd like to return my laptop, it's unused. This is a big purchase so please process the refund quickly.",
                                          "If this is not sorted I will escalate to a manager."]),
    ("CUST-009", "ORD-1010", "chat", 8, ["Refund my bluetooth speaker. This is the worst service, third time I am asking!",
                                         "I will post this on social media and file a chargeback."]),
    ("CUST-010", "ORD-1011", "call", 26, ["Tracking says my backpack was delivered but I never received the package.",
                                          "It is missing, please help."]),
    ("CUST-011", "ORD-1012", "chat", 40, ["I got the scented candle set as a gift and want to return it for a refund."]),
    ("CUST-012", "ORD-1013", "email", 20, ["Please refund the designer wallet, I changed my mind. I'm in Singapore."]),
    ("CUST-013", "ORD-1014", "chat", 9, ["I cancelled the office chair order. When will I get my refund?"]),
    ("CUST-014", "ORD-1015", "email", 72, ["My coffee machine stopped working after two months. It is faulty.",
                                           "Is it still under warranty?"]),
    ("CUST-015", "ORD-1016", "chat", 4, ["Only two of the three bedsheets in my combo were delivered, one is missing.",
                                         "Can I get a partial refund?"]),
    ("CUST-001", "ORD-1002", "chat", 3, ["Return request for the phone case please, unused, thanks."]),
    # --- non-order conversations: technical, billing, delivery, feedback, churn
    ("CUST-003", None, "chat", 1, ["The app keeps crashing at checkout and I cannot place my order.",
                                   "I tried three times, same error on the payment page."]),
    ("CUST-004", None, "email", 7, ["I am not receiving the OTP to log in. Tried again and again for an hour.",
                                    "This is ridiculous, I cannot access my account."]),
    ("CUST-008", None, "chat", 2, ["The website shows an error when I open my orders page. Annoyed because I need my invoice."]),
    ("CUST-011", None, "chat", 30, ["Login works but the app shows a blank page after the update. Bug?"]),
    ("CUST-002", None, "email", 10, ["I was charged twice for the same order, my card was debited two times.",
                                     "Please reverse the double charge."]),
    ("CUST-005", None, "chat", 15, ["My refund from last week is still not credited to my UPI account.",
                                    "Still not received, no one is helping."]),
    ("CUST-012", None, "email", 3, ["Payment was deducted but the order failed. Where is my money? Unacceptable."]),
    ("CUST-006", None, "chat", 22, ["My delivery is late by four days and tracking has not updated. When will it arrive?"]),
    ("CUST-013", None, "call", 13, ["The courier says the shipment is delayed due to weather. Can you confirm the new date?"]),
    ("CUST-010", None, "chat", 3, ["Package not received yet and the delivery date has passed. Third time I am asking!",
                                   "I want to speak to a manager."]),
    ("CUST-015", None, "email", 60, ["Great service overall, thank you! It would be great if you could add an option to schedule delivery slots."]),
    ("CUST-001", None, "chat", 44, ["Love the app. Please add a feature to save multiple addresses, it would be great."]),
    ("CUST-008", None, "email", 1, ["I am a premium member and I am disappointed. Third order with problems.",
                                    "If this continues I will cancel my account and switching to another site."]),
    ("CUST-014", None, "chat", 18, ["Worst experience, never buy from here again. Going elsewhere.",
                                    "Delete my account."]),
    ("CUST-007", None, "chat", 5, ["How long do card refunds take to reach my bank?"]),
    ("CUST-009", None, "email", 11, ["I want to know your return policy for electronics bought during the sale."]),
]


def conversations(now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    out = []
    for i, (cust, order, channel, hours_ago, lines) in enumerate(_SCRIPTS, start=1):
        turns = []
        for line in lines:
            turns.append({"speaker": "customer", "text": line})
            turns.append({"speaker": "agent", "text": "Thanks for reaching out, I'm looking into this now."})
        out.append({
            "conversation_id": f"CONV-{i:04d}", "customer_id": cust, "order_id": order, "channel": channel,
            "created_at": (now - timedelta(hours=hours_ago)).isoformat(timespec="seconds"), "turns": turns,
        })
    return out
