# Laws of engineering, and what holds this to them

164 names of laws, principles and patterns, from two lists, sorted by what can be done with them: 52 are held by a test or by the
code, 50 became 15 questions for the review of a change, 49 cannot be passed or failed by code, and 13 are another name for one of the
others. Nobody can ask 164 questions of each change, so there are 15. Nothing checks yet that they are answered. The laws of how a page
is used are apart, in [site/README.md](site/README.md#easy-to-use).

## Questions for every change

A reviewer answers them, not the author. "Does not apply" is an answer. "Probably" is not.

1. **What is each new part for, and does every line of it sit where its data is?** (SRP, GRASP, cohesion and coupling, encapsulation, interface segregation, Demeter, tell don't ask, Hollywood principle, composition over inheritance, goto considered harmful)
2. **Is there a smaller way that passes the same tests? What runs this today?** (KISS, YAGNI, Gall, Wirth, open-closed)
3. **Does each stand-in of a test fail, hang and say "none" the way the real one does?** (Liskov)
4. **Is the result right if this happens twice, at the same time as another, or before its cause? Which condition or lock makes it so?** (Causal consistency, CALM, CQS, leaky abstractions)
5. **How old may an answer be that this reads, and does anything decide by a copy that lags?** (PACELC, CQRS)
6. **What refuses or delays the work when more comes than this can do? Do the numbers for copies, loops and time still fit together?** (Backpressure, token and leaky bucket, Little, queueing theory, Amdahl, universal scalability)
7. **Does every call, loop, process and job end by itself, before the one that waits for it gives up?** (Halting problem, tail latency)
8. **For each new way to fail: which test goes red, which line of the log says it, and what answers it?** (Ashby, Kernighan, cyclomatic complexity, equivalence partitioning, Heisenbug)
9. **Why was the check, limit, field or route there that this takes away, and who still uses it?** (Chesterton's fence, deprecation window, SemVer)
10. **How does this go back, and who notices if it has to?** (Canary release)
11. **Does each name say all that it does? Does each refusal say what to do next? Does a person get new work from this, or wait without a sign?** (Least astonishment, Tesler, psychological acceptability, Doherty)
12. **Has someone who did not write it looked at this very commit? Can its author change how their own work is measured?** (Linus, Campbell)
13. **Is new cryptography done by a library and checked against a published example? Does TLS use keys that last for one connection?** (Schneier, forward secrecy)
14. **Which new identity, right, secret, public address or stored data does this add, and would one that is there do?** (Economy of mechanism)
15. **Which measurement asked for this to be faster? How much longer do the tests take now?** (Knuth's optimization premise, Boyd)

## Held

A test or a line of code, here or in [webhook-platform](https://github.com/oplf-svg/webhook-platform). The last column says how far that goes,
and where it ends. `test_laws.py` checks that each file and test of this repo that is named here is still there. It does not check
that the test is enough, nor what is in webhook-platform.

| Law | Held by | Its limits |
|---|---|---|
| ACID | [`test_7_the_worker_is_killed`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/test_steps.py), [`A_finish_counts_only_with_its_transaction`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/InboxTests.cs) | For PostgreSQL. AWS and Google have stores of another kind, with tests of their own. |
| Backward compatibility | [`test_the_same_tables`](live/deploy/test_undo.py), [`test_other_tables`](live/deploy/test_undo.py) | No test runs the old program on a new set of tables. The undo goes back only between versions with the same tables. |
| Bit rot | [`test_what_the_clock_starts`](bootstrap/scripts/test_workflows.py) | It starts looks at what runs. The tests themselves run only for a pull request. |
| Blue-green | [`test_google.py`](site/deploy/test_google.py), [`aws_lambda_alias`](live-aws/infra/main.tf) | Of the receivers only the one on AWS keeps a pointer between versions. The site's copies on AWS and Azure have no second colour. |
| Boundary value analysis | [`Five_minutes_either_way`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/EnvelopeTests.cs) |  |
| Bulkhead | [`live-aws.tftest.hcl`](live-aws/infra/tests/live-aws.tftest.hcl), [`arena.tftest.hcl`](arena/infra/tests/arena.tftest.hcl) | In the container for Azure, a worker that breaks ends the receiver with it. Both start again. |
| CAP | [`test_16_the_standby_does_not_answer`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/test_steps.py) | Shown with a second database that exists only in the test. No database in use has one. |
| Chaos engineering | [`test_everything_at_once`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/test_storm.py) | On one machine, in tests. The arena attacks a copy on AWS on purpose, not the receivers that are in use. |
| Circuit breaker | [`falls back to GitHub at its own pace when the receiver does not answer, and says so`](site/e2e/live.spec.ts) | Only the page has one. On Azure the worker asks a database that is away again every 5 seconds, for as long as it is away. |
| Complete mediation | [`Forged_events_are_refused`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/ApiTests.cs), [`test_nobody_reaches_a_version_or_the_pointer_another_way`](live-aws/deploy/test_deploy.py) | The rate limit of oplf.dev is not in front of the copies' own addresses. |
| Connascence | [`test_the_copies_are_the_same_everywhere`](arena/deploy/test_stack.py) |  |
| Constant-time execution | [`FixedTimeEquals`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/src/Platform.Core/Signature.cs) | By the code only. No test would notice a comparison that takes more or less time. |
| Convention over configuration | [`test_runs_the_checks_of_every_folder`](.github/scripts/test_more_checks.py) |  |
| Defense in depth | [`test_the_safety_net_alone`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/test_steps.py) |  |
| Dependency hell | [`packages.test.mjs`](site/scripts/packages.test.mjs), [`tests.sh`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/.github/scripts/tests.sh) |  |
| Dependency inversion | [`It_refers_to_nothing_that_could_tell_it_of_an_attack`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/HealerTests.cs) | Shown only for the healer. |
| DRY | [`test_each_timeout_is_its_lease_minus_ten_seconds`](arena/deploy/test_stack.py), [`test_harmless.py`](.github/scripts/test_harmless.py) | Much is written more than once, and tests keep only some of it in step. What keeps ids and names out of a tool's error stands in five scripts, one for each folder. The test tries them with the errors it lists, and lets through names written as plain words after `Error:`. |
| Eventual consistency | [`In_any_order_the_run_ends_as_the_newest_news_said`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/LambdaTests.cs) |  |
| Fail-fast | [`A_setting_that_makes_no_sense_stops_the_start`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/WorkerTests.cs) |  |
| Fail open or closed | [`test_in_doubt_nothing_is_touched`](live-aws/deploy/test_undo.py) | Before a deploy, `once` does not stop where there is no store yet, or on Azure no count yet. |
| Fail-safe | [`test_a_stop_at_any_point_of_a_deploy_stays`](arena/deploy/test_deploy.py) |  |
| Failover | [`the_balancer_tries_the_front_first_and_fails_over_to_the_other`](dns/infra/tests/dns.tftest.hcl) | The test reads the balancer's settings. No failover has been timed. It is for the site only: Azure's receiver has one copy and one database. |
| Goodhart | [`wrong.py`](arena/parts/wrong.py), [`wrong.py`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/wrong.py), [`count.py`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/count.py) | Who changes the code can change these too. |
| Graceful degradation | [`live.spec.ts`](site/e2e/live.spec.ts) |  |
| Head-of-line blocking | [`Nobody_waits_for_a_row_that_somebody_holds`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/InboxTests.cs) | For PostgreSQL. AWS and Google have stores of another kind, with tests of their own. |
| Hoare's logic | [`001_inbox.sql`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/db/001_inbox.sql) | By the database. For most of these rules no test would notice that one is gone. |
| Hyrum | [`test_each_sentence_is_one_that_our_scripts_print`](.github/scripts/test_watch.py) |  |
| Idempotency | [`The_same_event_again_is_only_counted`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/InboxTests.cs) |  |
| Immutable infrastructure | [`live.tftest.hcl`](live/infra/tests/live.tftest.hcl) |  |
| Information hiding | [`The_receiver_on_AWS_has_nothing_of_another_cloud`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/LambdaTests.cs) |  |
| Kerckhoffs | [`The_published_example_is_right`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/SignatureTests.cs) |  |
| Least privilege | [`bootstrap.tftest.hcl`](bootstrap/aws/tests/bootstrap.tftest.hcl), [`The_app_may_do_something_with_each_table_of_the_migrations_and_never_delete`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/RolesTests.cs) | On AWS, the role that deploys may change most services. Two roles may ask a table for a condition, and nothing of theirs does. |
| Murphy | [`test_everything_at_once`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/test_storm.py) |  |
| Mutation testing | [`wrong.py`](arena/parts/wrong.py), [`wrong.py`](arena/deploy/wrong.py), [`wrong.py`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/wrong.py) | Not for the receivers' deploys, the site, the domain, the night or the bootstrap. |
| Non-repudiation | [`test_the_signature_is_checked_with_every_condition`](live-aws/deploy/test_deploy.py) | Only the images are signed so that others can check it. A message signed with a shared secret does not prove which of the two wrote it. |
| Nyquist-Shannon | [`test_the_seconds_are_those_of_the_clock`](arena/parts/test_arena.py) | A slow answer can leave up to 6 seconds between two looks. An outage that is shorter and falls in between is not seen. More than 6 is never called survived. |
| Poka-yoke | [`001_inbox.sql`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/db/001_inbox.sql), [`run.sh`](bootstrap/scripts/run.sh) | For the table, by the database only. |
| Postel | [`Anything_that_is_not_the_whole_signature_is_refused`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/SignatureTests.cs), [`A_field_that_is_not_known_is_passed_over`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/OrderTests.cs) | On purpose only for fields and signatures of a kind that is not known. What is known is read strictly. |
| Read your writes | [`ConsistentRead`](arena/parts/rounds.py) | By the code only, no test would notice a change. The arena's list of rounds and `/live.json` may lag. |
| Replay protection | [`A_recorded_body_sent_again_under_new_ids_changes_nothing`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/GitHubFeedTests.cs) |  |
| Retry storm | [`Each_wait_is_longer_than_the_one_before`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/WorkerTests.cs), [`Refused_every_time_it_gives_up_and_says_so`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/GoogleTests.cs) | An event that always runs out of time in the database is tried again without end, every 5 to 10 seconds. |
| Separation of concerns | [`The_receiver_on_Google_has_nothing_of_another_cloud_and_no_package`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/GoogleTests.cs) |  |
| Separation of privilege | [`test_only_the_undo_jobs_run_as_the_undo`](bootstrap/scripts/test_workflows.py) | The code and the approval come from two identities. Since 28 December 2026 Claude, which writes the code, also approves from the owner's account, on the owner's instruction. So the identities are apart, the judgement is not. Since 30 December 2026 the deploys of the receivers on Azure and AWS ask for no approval of their own: the one before the merge is all there is. The same now holds for the site, which deploys as an identity of its own. |
| Shift-left testing | [`ci.yml`](.github/workflows/ci.yml) |  |
| Signal to noise | [`After_that_it_is_one_line_a_minute`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/RefusalsTests.cs) | On AWS and Google, the last count of a burst of refusals is not said until there is another one. |
| Software aging | [`Made_up_feeds_are_said_as_one_and_not_by_their_names`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/LambdaTests.cs) | For one list in memory. Nothing runs long enough in a test to show a leak. |
| Strong consistency | [`test_it_only_scans_the_one_table_and_only_three_fields`](live-aws/deploy/test_once.py), [`healer_aws.reads_what_was`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/wrong.py) |  |
| Thundering herd | [`Events_that_met_trouble_do_not_come_back_together`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/WorkerTests.cs) | Steps that failed for another reason come back together. |
| Timing side channels | [`Every_feed_is_checked_against_as_many_secrets`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/FeedsTests.cs) | The time itself is not measured. |
| Twelve-factor | [`OneProcessTests.cs`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/OneProcessTests.cs) | The secrets of the feeds come from a file, on purpose. |
| Two generals | [`test_10_the_answer_to_a_commit_is_lost`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/crash/test_steps.py) | For PostgreSQL. AWS and Google have stores of another kind, with tests of their own. |
| Zero trust | [`bootstrap.tftest.hcl`](bootstrap/aws/tests/bootstrap.tftest.hcl), [`SignInTests.cs`](https://github.com/oplf-svg/webhook-platform/blob/0944e39a15ecc346867e203c79002e88e31b742b/tests/Platform.Tests/SignInTests.cs) | The firewall of Azure's database lets in any service of Azure. The sign-in behind it does not. |

## Nothing to pass or fail

| Why | Laws |
|---|---|
| About people, teams and habits | Bike shedding, Brooks, Conway, inverse Conway, Cunningham, Hofstadter, ninety-ninety, rubber duck, second system, yak shaving |
| About the industry, hardware or networks as a whole | Atwood, Dennard, Greenspun, Koomey, Kryder, Metcalfe, Moore, no silver bullet, Pareto in defects, Sturgeon, worse is better, Zawinski |
| Theory about what programs can and cannot do. No change passes or fails it | Böhm-Jacopini, Church-Turing, Cook-Levin, Curry-Howard, FLP, Gödel, P vs NP, pumping lemma, Rice, Turing completeness |
| Nothing here does what they are about: many nodes that agree, a channel, a game, a transport of its own, a job spread over more processors, a recursion to solve | AIMD, Byzantine generals, coyote time, Gustafson, input buffering, master theorem, Nagle, Paxos and Raft, Shannon capacity, TCP slow start |
| Names for a kind of bug, a measure without a limit that means something, or a way to choose between explanations | Bohrenbug, Halstead, Mandelbug, Occam, Schrödinbug |
| No law of software by this name was found | Farley, Wozniak |

## Other names

The law that each one means is in brackets: BASE (eventual consistency), Brewer's conjecture (CAP), CAP corollary and Brewer's PACELC (PACELC), Fischer-Lynch-Paterson (FLP), Paxos quorums (Paxos and Raft), Amdahl's bottleneck (Amdahl), Gustafson-Barsis (Gustafson), SOLID (its five), Unix philosophy and do one thing well (SRP), Little for queues (Little), open design (Kerckhoffs).
