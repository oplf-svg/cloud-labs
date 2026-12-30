"""Asks GitHub again, after a wait, when it answered with something that passes by itself: 429, 500, 502, 503, 504, or nothing at all.

Any other answer is given back at the first try, a refusal above all. A lasting error comes back as it was, so whoever asked says it
as before. All questions of one Patience together wait at most about a minute. A script makes one for its process or for one use,
so a job with several of them can wait longer. Where an answer says how long to wait (Retry-After), that is waited, and if it does
not fit into the minute, the answer comes back at once. Only for what may be asked twice: never for a request that changes something.
"""

import email.utils
import http.client
import time
import urllib.error

PASSING = (429, 500, 502, 503, 504)
WAITS = (5, 15, 30)
MOST = 60


class Answer(tuple):
    """An answer as its caller has it, with the seconds that its Retry-After asks for."""

    after = None


def asked_to_wait(headers):
    said = headers and (headers.get("Retry-After") or headers.get("retry-after"))
    if not said:
        return None
    if said.strip().isdecimal():
        return int(said)
    try:
        return max(0, email.utils.parsedate_to_datetime(said).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def answer(headers, *values):
    """For a caller that turns an answer into a tuple, so that its Retry-After is not lost."""
    made = Answer(values)
    made.after = asked_to_wait(headers)
    return made


class Patience:
    def __init__(self, sleep=time.sleep, clock=time.monotonic):
        self.sleep, self.clock, self.spent = sleep, clock, 0

    def __call__(self, ask, status=lambda answer: None):
        """ask() is the question, status(answer) the HTTP status in its answer, where an answer can be an error."""
        waits = iter(WAITS)
        while True:
            began, failed, after = self.clock(), None, None
            try:
                answer = ask()
                if status(answer) not in PASSING:
                    return answer
                after = getattr(answer, "after", None)
            except urllib.error.HTTPError as problem:
                if problem.code not in PASSING:
                    raise
                failed, after = problem, asked_to_wait(problem.headers)
            except (OSError, http.client.HTTPException) as problem:
                failed = problem
            # What a try that failed took counts too: a request can wait for half a minute before it gives up.
            self.spent += self.clock() - began
            wait = next(waits, None)
            if wait is not None and after is not None:
                wait = after
            if wait is None or self.spent + wait > MOST:
                if failed:
                    raise failed
                return answer
            self.sleep(wait)
            self.spent += wait
