"""The drill of the manual flip: how long from a person's decision until the apex answers from the other copy.

Start it first, then change DNS_FRONT and approve the dns run (dns/README.md, "The manual flip"). It asks for
https://DOMAIN/files.txt every few seconds, as any visitor does, and stops once three answers in a row come from the copy it
waits for (by the header every copy sends with its own name, names.json's front.copy_header) and serve the same /files.txt as that copy does under its own name. It prints the time
of each change it sees, and at the end the minutes and seconds since it started. It needs no sign-in and changes nothing.

    python3 dns/look/drill.py azure            # wait for azure, for 30 minutes at most
    python3 dns/look/drill.py aws --minutes 15
"""

import argparse
import datetime
import os
import sys
import time

from zone import NAMES, challenged, fetch, served_by

IN_A_ROW = 3


def drill(target, domain, get=fetch, clock=time.monotonic, sleep=time.sleep, every=5, minutes=30):
    """0 once the apex answers from target IN_A_ROW times in a row, 1 if it did not in time. Prints what it sees."""
    if target not in NAMES["front"]["clouds"]:
        print(f"drill: {target} is not one of names.json's front.clouds.")
        return 1
    start, last, in_a_row = clock(), "", 0
    print(f"drill: started {datetime.datetime.now(datetime.timezone.utc):%H:%M:%S} UTC, waiting for {target}.", flush=True)
    while clock() - start <= minutes * 60:
        answer = get(f"https://{domain}/files.txt")
        status, headers, body = answer
        if challenged(answer):
            seen = "a challenge of Cloudflare"
        elif status != 200:
            seen = f"answer {status if status is not None else 'nothing'}"
        else:
            seen = served_by(headers) or "a copy that does not say which it is"
        if seen != last:
            print(f"drill: {elapsed(clock() - start)} {seen}", flush=True)
            last = seen
        own = get(f"https://{NAMES['copies'][target]['name']}.{domain}/files.txt") if seen == target else None
        in_a_row = in_a_row + 1 if own and own[0] == 200 and own[2] == body else 0
        if in_a_row >= IN_A_ROW:
            print(f"drill: the apex answers from {target}, {elapsed(clock() - start)} after the start.")
            return 0
        sleep(every)
    print(f"drill: the apex did not answer from {target} within {minutes} minutes.")
    return 1


def elapsed(seconds):
    return f"{int(seconds) // 60:02d}:{int(seconds) % 60:02d}"


def main(argv=None, env=os.environ, get=fetch, clock=time.monotonic, sleep=time.sleep):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", help="the copy the apex should answer from next")
    parser.add_argument("--minutes", type=int, default=30)
    arguments = parser.parse_args(argv)
    domain = (env.get("DNS_DOMAIN") or NAMES["domain"]).strip().lower().rstrip(".")
    return drill(arguments.target, domain, get, clock, sleep, minutes=arguments.minutes)


if __name__ == "__main__":
    sys.exit(main())
