"""Technical terms a non-technical reader may not know, with plain definitions.

Used by the reviewer (a term must be explained in the glossary) and by the templated
fallback writer (which fills the glossary itself).
"""

import re

JARGON: dict[str, str] = {
    "idempotency": "Making sure repeating the same action has the same effect as doing it once.",
    "idempotent": "Safe to repeat: doing it twice has the same effect as once.",
    "payload": "The data sent in a request.",
    "latency": "How long a system takes to respond.",
    "endpoint": "A web address that a program can call to get or change data.",
    "regression": "A problem that appears in something that used to work.",
    "race condition": "A bug that happens when two actions overlap in an unlucky order.",
    "5xx": "A server error: the system failed on its side.",
    "4xx": "A request error: the system refused or could not understand the request.",
    "csrf": "An attack that tricks a signed-in user's browser into doing something unintended.",
    "xss": "An attack that makes a web page run a stranger's code.",
    "jwt": "A signed token a system uses to remember who is logged in.",
    "sql injection": "An attack that sends database commands through an ordinary input box.",
    "throughput": "How much work a system completes in a given time.",
    "null pointer": "A programming error caused by using something that does not exist.",
    "stack trace": "A technical record of where a program failed.",
}


def terms_in(text: str) -> list[str]:
    lowered = text.lower()
    return [t for t in JARGON if re.search(rf"\b{re.escape(t)}\b", lowered)]


def glossary_for(text: str) -> dict[str, str]:
    return {term: JARGON[term] for term in terms_in(text)}
