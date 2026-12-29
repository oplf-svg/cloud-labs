# The arena

A small copy of the platform on AWS that visitors may take down, to watch it come back. **It does not run yet:** here are only its parts,
and tests that play whole rounds without a cloud.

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

**Who may do what, and when.** A round is starting, running, judging, resetting. Each part takes it from the one before with one conditional
write, for a fixed time, and AWS ends the part before that time is over. So a part that AWS starts twice, or late, does nothing. The result
goes first to a file that nobody can write over, and the table says what the file says.

**Limits.** One round at a time, five minutes from start to start, 20 a day for all visitors together and 5 for the owner. A round sends at most
1,500 requests of its own, and fewer than 2,000 with the healer's and the reset's.

**When an attack wins,** it is tried three times more by itself, once for each attack and version of the platform.

The tests: `bash checks.sh`. In CI the rules of the table also run against DynamoDB's own local version, and [wrong.py](parts/wrong.py) makes
one mistake after the other in a copy, each of which the tests have to notice.
