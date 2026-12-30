# The arena

A small copy of the platform on AWS that visitors may take down, to watch it come back. **It is not open yet:** only the
owner can start a round until real rounds have shown that it holds.

| Part | Does |
|---|---|
| [door.py](parts/door.py) | Tells how the round stands, and starts one. It takes one word from a list of five |
| [play.py](parts/play.py) | Sends 51 made-up messages in 110 seconds, and does the attack at second 20 |
| the healer | Puts right what is wrong. It is [webhook-platform's](https://github.com/oplf-svg/webhook-platform/tree/main/src/Platform.Healer), and is told the name of the round and nothing else |
| [judge.py](parts/judge.py) | Works out by itself what was sent, compares every field, and says who won |
| [reset.py](parts/reset.py) | Puts everything back and tries it once. If the try fails, nobody can start a round |

The attacks: switch the server off, release a broken version, change a stored record, forge messages, send everything ten times.

**Three verdicts.** Survived, won by the attack, or could not be judged. If a step is missing, a part died or the attack did not land, it is the
third, and never the first. One refused message is no outage: it takes three in a row, which is also when the healer begins. A forged
message that is accepted has won, whatever else went wrong.

**Somebody else sends too.** The receiver's address is public, so anybody can keep all of its copies busy, and then AWS refuses the round's
messages. That is not judged ("crowded"), and it must not hide a loss: every refusal from ten seconds before the deadline on has to be
AWS's own 429 with every copy switched on and the good version in place, and nothing that was taken may be missing or wrong. Copies that
hang also lead to 429s, but then many requests get no answer at all; one or two of those are let pass, three are a loss. So a flood can
keep a round from being judged. What is not measured yet: if AWS needs more than ten seconds until copies that were given back answer, a
healer that is just too late could look crowded. How long AWS takes there at most is not settled yet.

**Who may do what, and when.** A round is starting, running, judging, resetting. Each part takes it from the one before with one conditional
write, for a fixed time, and AWS ends the part before that time is over. So a part that AWS starts twice, or late, does nothing. The result
goes first to a file that nobody can write over, and the table says what the file says.

**Limits.** One round at a time, five minutes from start to start, 20 a day for all visitors together and 5 for the owner (all 25 for the owner while visitors may not
start). A round sends at most
1,500 requests of its own, and fewer than 2,000 with the healer's and the reset's.

**Three a day for one visitor.** The door takes the address from AWS, never from a header, and keeps only a hash of it under a random
key that is new each day (of IPv6, of its first 64 bits). Only starts that got the one place are counted. After midnight UTC the reset wipes key and
hashes, at its next run that works. This is no wall: whoever has several addresses has more rounds, up to the day's 20, and people
who share an address share the three. The key lies beside the hashes, so whoever may read the table can, that day, work out which
IPv4 addresses they stand for.

**A name that no round has** is remembered by each copy of the door, at most 1,000 of them, so that asking again reads nothing: for one
second if the name is of the last ten minutes, else for five minutes.

**When an attack wins,** it is tried three times more by itself, once for each attack and version of the platform.

## The stack

[infra/](infra) makes the six functions, four tables, the two addresses and the automatic stop, in London.
[arena.json](arena.json) names webhook-platform's image. `on` there only says whether visitors may start a round.

[deploy/deploy.py](deploy/deploy.py) has the steps of live-aws (look, apply, stop, start). A deploy first takes the arena for itself, so
no round is under way, and waits at the end until the reset has tried it. Before anything is made, it checks that the account has
room for the reserved copies. The broken version for the second attack is published before
the good one.

**The stop** has to win against the parts that may set the receiver's copies: the healer and the reset, which give them back, and the
round, which holds the same right. So it takes the copies of the reset, the healer and the round first, then those of the door and the
receiver, waits 210 seconds until whatever still ran is gone, and sets the receiver to 0 once more. A switch-off that fails is tried
three times.

**A stop always wins.** A deploy that finds a part switched off since it looked applies nothing more and does not arm the automatic
stop again. One that comes during the last apply has not reached what Terraform set after it, so the deploy takes everything off
again, and so it does if an apply fails while a part is off. `start` watches for longer than a stop takes, and takes everything off again if it sees one. A deploy that switches
a stopped arena on watches in the same way, because Terraform may have written over such a stop. If it fails, the arena goes back to off. While a part is off and the reset is on,
the arena is never given back to the reset: it stays held, for an hour at most, and the run says to stop it again.

**An arena that stays stuck** sends a mail. After each round the reset puts everything back and tries it. If that goes wrong nobody can
start a round, and it tries again, five to eight minutes later. The second failure within half an hour mails, once for as long as it
goes on failing. If a deploy holds a stuck arena for so long that those failures are over half an hour old, and it is still stuck
afterwards, it mails again. Nothing mails if the reset or a round is never started, while a deploy that died still holds the arena, for
an hour at most, or if the door is broken, so that nobody can ask for a round.

**The owner's rounds** are the step `rounds`: one attack up to five times, or all five once. While `on` is false nobody else plays, and
the owner has the visitors' 20 of the day as well as the own 5.

**Cost** (AWS's London prices, free amounts not counted; how long and how often things run in a round is estimated, not measured):

| | A month |
|---|---|
| Expected, at 25 rounds a day | about 3.60 USD |
| Ceiling: the door (100,000 calls a day) and the receiver (60,000) both just under their limits every single day | about 7.90 USD |

The limits are not set lower, because they would switch the arena off on the very day that people come.

**Before visitors may start,** every attack had to be played ten times on AWS. That was done by 30 December 2026: 50 rounds, all
survived. What is left is the owner's yes. [site/evidence/arena](../site/evidence/arena) holds one file a round, with every round up to
its newest one; rounds played later may not be there yet. The site's page ([site/pages/src/arena](../site/pages/src/arena)) counts all of those and plays the newest of each
attack. Its tests use rounds that [made_up.py](parts/made_up.py) plays with the real parts.

The tests: `bash checks.sh`. In CI the rules of the table also run against DynamoDB's own local version, and [wrong.py](parts/wrong.py) makes
one mistake after the other in a copy, each of which the tests have to notice.
