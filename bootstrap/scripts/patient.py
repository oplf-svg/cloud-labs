"""Asks GitHub again, after a wait, when it answered with something that passes by itself: 429, 500, 502, 503, 504, or nothing at all.

Any other answer is given back at the first try, a refusal above all. A lasting error comes back as it was, so whoever asked says it
as before. One Patience is one job's: all its questions together wait at most about a minute. Only for what may be asked twice:
never for a request that changes something.
"""

import http.client
import time
import urllib.error

PASSING = (429, 500, 502, 503, 504)
WAITS = (5, 15, 30)
MOST = 60


class Patience:
    def __init__(self, sleep=time.sleep, clock=time.monotonic):
        self.sleep, self.clock, self.spent = sleep, clock, 0

    def __call__(self, ask, status=lambda answer: None):
        """ask() is the question, status(answer) the HTTP status in its answer, where an answer can be an error."""
        waits = iter(WAITS)
        while True:
            began, failed = self.clock(), None
            try:
                answer = ask()
                if status(answer) not in PASSING:
                    return answer
            except urllib.error.HTTPError as problem:
                if problem.code not in PASSING:
                    raise
                failed = problem
            except (OSError, http.client.HTTPException) as problem:
                failed = problem
            # What a try that failed took counts too: a request can wait for half a minute before it gives up.
            self.spent += self.clock() - began
            wait = next(waits, None)
            if wait is None or self.spent + wait > MOST:
                if failed:
                    raise failed
                return answer
            self.sleep(wait)
            self.spent += wait
