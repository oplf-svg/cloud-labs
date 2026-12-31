# The live feed on AWS

GitHub tells [webhook-platform](https://github.com/oplf-svg/webhook-platform) about every run of this repo's workflows, signed,
within seconds. This folder is the receiver for the AWS copy of the site: webhook-platform's function on AWS Lambda, London
(eu-west-2), which keeps each delivery once and gives that copy's page `/live/` the newest runs as `/live.json`.

It stays through the night, like [live](../live), and is a stack of its own: its own secret, its own table, its own state, its
own role. It names nothing of any other cloud and reaches none (the owner's rule: no process goes from one cloud to another), and
the tests say so.

## What it is

| Part | What | Size |
|---|---|---|
| `live-receiver` | webhook-platform's function: `POST /hooks/github-cloud-labs`, `GET /live.json`. .NET 10, arm64 | 256 MB, 10 s, at most 5 at once while on, 0 while off |
| alias `live` | The pointer: which published version of the function answers. Each deploy that changes the function publishes a version and moves the pointer to it. AWS keeps every version, its settings too, so no secret may stand in them | on one version, for every call |
| its function URL | The address of the pointer on the internet, HTTPS only, no sign-in of AWS's: GitHub's signature is the wall. No CORS of the URL's own: the function answers only the AWS site's origin | |
| `live` | DynamoDB table: key `pk`, index `newest` (`shown_pk`, `shown_sk`), projection ALL. Nothing expires: a forgotten delivery could be sent again as new. Deletion protection on | 10 read and 10 write units, the index 5 and 5 |
| `/aws/lambda/live-receiver` | The function's logs, JSON, kept 30 days. Lambda's own lines per request are left out (system level WARN), so a flood writes none | |
| role `live-receiver` | The function's role, made by the bootstrap, under the workload boundary: write and check items of its table, query its index, read its one parameter (and decrypt it through SSM only), write its logs. Nothing else, no reads of single items, no scans | |
| `live-requests-five-minutes`, `live-requests-day`, `live-stop` | The automatic stop. Its roles `live-stop` and `live-start-stop` are the bootstrap's too | |
| `live-refused-all`, `live-refused-many` | Mails about calls turned away below the stop. They stop nothing and say nothing when they are over. **All** (look today): in the last twelve hours an answer of 4xx other than 429 and not one write to the table, as with a wrong secret; while events arrive, strangers cannot set it off, and in twelve hours without an event one call of theirs is enough, for one mail. It can also mail once after a flood that the cost stop ended. **Many** (no hurry): more than 10 answers of 4xx in one minute; at most one mail a day | |
| `live-errors` | A mail when the address answers 5xx more than twice in 15 minutes (`Url5xxCount`): a 503 of the function itself when it cannot reach its table or its secret, and its crashes and timeouts. Not a 429 | |

The function's files come from webhook-platform's signed image, `ghcr.io/oplf-svg/webhook-platform`, by the fingerprint and
commit named in [live-aws.json](live-aws.json). Before each look and deploy, `gh attestation verify` has to show that
webhook-platform's `image.yml` built and signed it from `main` at that commit. `deploy.py` takes `/app/lambda/` out of it and
zips it, whatever platform the image is built for (today linux/amd64, for the API and the worker): the function runs on
arm64 with Lambda's own .NET, so `deploy.py` refuses files that hold machine code (a native library, a `runtimes/` folder, a
program) or bring their own .NET. It zips them the same way byte for byte each time, at the same path in every job, because the path is part of what the look shows
and the apply must match. Until such an image is named, `image` is `null` and only the table and the logs exist. With an image, `on` decides whether the function takes requests: it is made switched off (0 at once,
the URL answers 429).

The secret for GitHub's signature is an SSM parameter, `/live-receiver/github-secret` (SecureString, AWS's own key for SSM). The
owner types it in; no deploy writes it, and no state, plan or setting holds it. It is used by this receiver alone.

**One address, the pointer's.** Until December 2026 the address belonged to the function itself, which always runs the newest
files and does not follow the pointer. GitHub's webhook and the site name the pointer's own address since then, and the old one is
removed. `deploy.py` refuses to delete an address, but for that one and its two rights, and only while the pointer's stays as it
is. An address of the function itself is red from then on. Terraform's provider had added two rights of its own beside the old
address (`FunctionURLAllowPublicAccess` and `FunctionURLAllowInvokeAction`) and does not take them back: without an address they
let nobody in.

Every look checks what a plan would not show: one pointer and no other, for every call; no version with a policy or
an address of its own; and the policies of the function and of the pointer as this stack writes them.

AWS may take a deploy's files and then refuse to publish them. Terraform's next plan then has nothing to change, while the version
before goes on answering, and rightly. So after every apply `deploy.py` publishes what has no number yet and moves the pointer there,
and the morning look is red while the pointer does not stand on the newest files and settings. Running the deploy again repairs it.
A look before a deploy says so too, but goes on, so that the deploy can run.

If AWS refuses while the pointer's address is being made, Terraform wants to replace that address, and `deploy.py` refuses to. As long
as nobody uses it, delete it in the Lambda console (live-receiver → Aliases → live → Configuration → Function URL) and run the deploy again.

## Apart from the night

- Its own role, `gha-cloud-labs-live-aws`, which trusts one subject: a job of this repo in the environment `live-aws`, on
  `main`. No job there needs an approval (since 30 December 2026): only the merge into `main` does. It may manage the
  resources above, by name, and nothing else
  ([bootstrap/aws/live.tf](../bootstrap/aws/live.tf)). It makes and changes no role and no right: the receiver's three roles
  and what they may do are the bootstrap's, where the owner reads them in the plan. It may only hand each to its service.
- AWS gives the night's role delete rights in the whole account. So a deny, `live-aws-apart`, on all 15 roles of the three tiers
  lets them only look at the receiver's configuration: no change, no delete, no call, not its secret, not its items. One
  exception: cloud-labs' plan role, which looks before each deploy, may Scan the table, to check that each stored delivery was
  worked on once and, each morning, that every finished run is there. It prints numbers only. No other role may.
- The workload boundary, which every role that a pipeline makes carries, denies everything on the receiver to every role but the
  receiver's three. So no pipeline can make a role of another name that reaches it. To fit AWS's limit, the boundary names the
  receiver by pattern: **in CloudWatch, Lambda, EventBridge, CloudWatch Logs, Systems Manager, SNS and IAM roles under
  `/workload/`, any resource whose ARN has a part (after a `:` or a `/`) that starts with `live-`, in any region, and the
  DynamoDB table `live` in London, are the receiver's** (for example a log group `/aws/ecs/live-orders` too). Other stacks must
  not use such names. IAM takes no wildcard in an ARN's service, so each service is named. Only the function's role may open the secret, whatever call or path reaches it.
- No other role of the pipelines may ask SSM for the parameters under `/` or `/live-receiver`. A role that a pipeline makes may,
  and so learns that the secret exists and when it changed, but it cannot open it. Nobody else may change
  the default event bus, which carries the alarms to the stop; set a log policy for the whole account; or point a queue or a
  stream at the function.
- Its state is under `cloud-labs-live/` in the state bucket. The bucket's policy keeps the night and the apply of cloud-labs out
  of it and lets cloud-labs' plan role only read. The night's program lists `cloud-labs/` only. As for every repo's state, any
  role of the pipelines may list the names and sizes of the keys in the bucket, and nothing more.
- [stacks.json](../stacks.json) declares it as staying, on AWS only.
- [test_live_apart.py](../bootstrap/scripts/test_live_apart.py) fails if the night could ever touch it.

A deploy that a merge started runs only while the variable `UNDO` is exactly `on`; else it is red, changes nothing, and a person can start the workflow `live-aws` by hand, step `deploy`.

## The stop

1. **Automatic, within minutes.** More than `stop_after_requests_in_5_minutes` calls of the function in five minutes, or more
   than `stop_after_requests_in_a_day` in a day, set off an alarm. EventBridge starts the Automation `live-stop`, which sets the
   function's concurrency to 0: the URL answers 429. The alarm mails through the topic
   `live-aws-mail`. If EventBridge cannot start the runbook, or the runbook fails, two more mails say so
   (`live-stop-not-started`, `live-stop-failed`): then it is not off, and the step `stop` below takes it off.
2. **By hand:** the workflow `live-aws`, step `stop`: the same. It asks for no approval. Whoever has write access to the repo can start it.
3. **On again by hand:** the workflow `live-aws`, step `start`, or step `deploy` with `on` true, started by hand by whoever has write
   access. A merge does not switch it on: a deploy that a push started stops, red, when the receiver is off and `on` is true. `start` does
   nothing while live-aws.json says `on` false, nor while the last five minutes or the last day still hold more calls than
   the limits: the alarms count those from before the stop too, so it would be stopped again at once. After a stop for the
   day, that can last up to a day, unless a pull request raises the day's limit. Both switch it on and then put the alarms
   back to OK: EventBridge starts the stop only when an alarm turns to ALARM, so one still in ALARM would not stop it again.
   `start` is red if a minute and a half later the function is not on. A deploy that switches it on also refuses while the
   calls are above the limits, but does not look again afterwards: the mails say if the stop fires.
   The URL is open (GitHub cannot sign in to AWS), so a flood of forged requests is refused by the signature but still billed per
   request until the stop: at most `stop_after_requests_in_5_minutes` and a few minutes more. While it lasts, GitHub's own deliveries
   may get 429. CloudFront with a rate rule of AWS WAF in front would stop a flood earlier, at a monthly price; not done.
4. **On again by itself,** only while the variable `RESTART` is exactly `on`: the workflow `live-aws-restart` looks every four
   hours ([deploy/restart.py](deploy/restart.py), [after_stop.py](../bootstrap/scripts/after_stop.py)) and does what `start`
   does: on, the alarms armed, then it asks as a stranger. It does so only if all of this holds:
   - `live-aws.json` says `on` and the receiver is off.
   - **The stop was for the cost.** CloudWatch shows more calls than a limit in the five minutes or the day that ended shortly
     before the last call, at most 14 days ago, and that the rule `live-stop` then started its runbook, without a failure.
   - **Nobody stopped it by hand since those calls began:** no run of the step `stop`. A run that a person started counts as one
     unless its title says `step deploy` or `step start`, so a stop made before runs had these titles counts too. **Once the
     automatic stop has fired, a stop in AWS's console or with its command line at any time afterwards cannot be seen (there
     it changes nothing). Who wants the receiver to stay off uses the workflow's step `stop`, or sets `RESTART` to `off`.**
   - It is quiet: the day and the last five minutes are below the limits, and in the last hour every five minutes held no more
     requests, refused ones too, than the limit of five minutes, and the hour less than a twenty-fourth of the day's.
   - No deploy or switch of the workflow `live-aws` is at work or queued.
   - No run of the last 24 hours began to switch it on, also one that broke off.
   - No release was undone that `main` still names.
   The alarms are armed and looked at before it switches on, and again after. A stop that arrives while it switches wins: it
   is off again. It is also off again, and the run red, if the automatic stop is then not as it should be. A run that only waits, or leaves it off, is green and says why in one line. After a try that did not work, the runs
   of the next 24 hours are red while it is off, so that the watcher sees it. Where it is on and a stranger does not get the right
   answers, the runs stay red until the answers are right or a person has run `start` or `deploy`.
5. **The budget,** 2 USD a month on what carries the tag `stack = live-aws`, mails at 50 % spent and at 100 % expected. It stops
   nothing.

Each morning the workflow `live-aws` looks once by itself and turns red if what is live is not what `main` says, the automatic
stop included. Every look also turns red if the function's policy has a statement beyond the two of this stack, or one of those two grants
another right, to someone else, or without its condition and its value,
if anything makes Lambda call it (a queue or a stream), or if a rule of the stop has a second target: Terraform reads only what it
made, so these would not show in a plan. Then: run `live-aws`, step `start`. GitHub does not send again what failed in the meantime.

Every look is also red if the topic `live-aws-mail` has no confirmed subscription: then nobody would get the stop's mails
(as from 2 to 6 December 2026). It prints only how many there are, never where they go. Then: subscribe and confirm (step 4 below).

Every look also reads the claim `once` from the table itself ([deploy/once.py](deploy/once.py)): one scan, three fields, and for
each run the receiver's count `seen` against the deliveries stored about it. It prints only `runs checked N, seen==stored N,
mismatches N`, and any mismatch makes it red: a delivery worked on twice, or lost. The look's role needs `dynamodb:Scan` on the
table for this, which the bootstrap gives.

A scan is paged, not one moment. So a run that is off is read again, up to six readings, and judged when two readings in a row find
it the same: a delivery that comes in between can neither make nor hide a mismatch then. It is red too if the table lost something
between two readings, or a run never stood still. A first reading that looks right is not read again: a delivery that came between
its pages could hide a mismatch until the next look, since a mismatch stays in the table.

Where there is no table, or it holds no run, the look says `once: nothing was checked: …`. That is red (`once was not counted`)
only in the morning's look of a receiver that is on. The look before a deploy stays green, so a first deploy and a rebuild can
happen. After a rebuild the morning is red until a run has arrived.

Each morning's look also asks what `once` cannot see: a delivery that never got into the table
([lost.py](../bootstrap/scripts/lost.py)). It takes from GitHub's public API every run of cloud-labs that finished in the last 30 days
and more than an hour ago, and looks for each in the table, as completed or with a newer attempt. It prints
`lost: runs at GitHub N, stored N, missing N` and is red if one is missing, or if GitHub or the table did not answer.
Every check of the morning is made, also after a red one, and each reason has its line.

**When a run is missing:** find it by its number under Actions, and look at why its delivery failed (the repository's settings,
Webhooks, Recent deliveries). GitHub does not send it again by itself, and keeps the button "Redeliver" for 3 days. Later, start the
run again if that does no harm (GitHub allows it for 30 days): that is a newer attempt, and its delivery repairs the row. If neither
is possible, a pull request adds `{"run": …, "attempt": …, "why": "…"}` to
[bootstrap/accepted-losses.json](../bootstrap/accepted-losses.json).
Until one of the three, each morning is red, for 30 days after the run ended. A receiver that was off counts too: its events are lost.

**Asking GitHub again by itself.** While the variable `RESEND` is exactly `on`, the job `resend` of this workflow runs
[resend.py](../bootstrap/scripts/resend.py) with the token of an App that may do webhooks only. It asks GitHub to send a failed
delivery again for a run that the morning look proves missing, at most 150 a morning, the oldest first and two seconds apart, and only
while the receiver takes what GitHub sends now: the first it asks for, and every 20th, has to be shown as taken before it goes on. It
stops asking after 8 minutes, and says how many are left. It does not ask for a delivery that GitHub's list shows as sent again, nor in a
later attempt of a run, and one such job of this cloud runs at a time. That is not "once" for certain: a resend that GitHub does
not list yet can be asked for again. That does no harm: the receiver knows a delivery by the SHA-256 of its body, not by its ID,
and answers a repeat with "already here" (GitHub promises the same ID, not an identical body).

**Whether it arrived.** For a loss that it passes on, the look is not red. The job `proof` of the same run
([proof.py](../bootstrap/scripts/proof.py)), with the identity that can only look, reads the table until each of those runs is there,
for five minutes at most, and says how many were healed and which. It is red when one did not arrive, when that cannot be told, and
on the third morning with a loss within seven days, also when all arrived: the software does not settle that alone. Where nothing is
asked, because `RESEND` is off, the look is red as before. It is red too, and the run named, where the receiver had answered
`not stored`: it was up and could not keep what it was sent, so the event being there now does not settle it.

After each deploy that leaves the function on, the deploy asks it as a stranger would, at its own `hooks/github-cloud-labs`: once
with a well-formed signature made with a key that is thrown away (it must answer 401 `{"result":"refused"}`), once without a
signature (400 `{"result":"malformed"}`). No secret is read for it. Each is tried up to six times, ten seconds apart, while the
function wakes (no answer, 502, 503, 504). The lines it prints are read word for word by the site's importer; a `FAIL` line makes
the deploy red. While the function is off (it answers 429) it is not asked, and the deploy says so.

After a deploy that leaves the receiver on, the jobs `probe` and `arrived` look whether what GitHub really sends still gets in
([arrived.py](../bootstrap/scripts/arrived.py)): the first starts `probe.yml`, a workflow that does nothing, and the second waits up to
ten minutes until that run stands in the receiver's public list, up to its end. If it does not, the two other receivers are asked.
Red with "the new version should not stay" means that GitHub's message reached another receiver and not this one. If the deploy
changed the receiver, put the image in `live-aws.json` back with a pull request, whose deploy starts by itself; if not, look at the webhook and
its secret. Any other red does not show for sure that the new version is at fault, and says why. To test again, start the job `probe`
again, not `arrived` alone. The step `start` is not followed by this test: only the next morning's look sees what is missing then.

### Undo

While the variable `UNDO` is `on`, the job `undo` ([undo.py](deploy/undo.py)) follows every deploy, and no person approves it. If the
deploy or the arrival test is red it asks the receiver again itself. If strangers get a wrong answer three times, or GitHub's news
reached this receiver before the deploy and only another one after it, it moves the pointer `live` back to the version that answered before this deploy, and the arrival
test runs once more. The run stays red. A missing delivery alone moves nothing where the receiver kept turning calls away as the
arrival test began: that test says so and is red. In doubt it does nothing. Its identity can move that pointer and nothing else
([undo.tf](../bootstrap/aws/undo.tf)).

The pointer's description on AWS says which run moved it, from where, whether that was undone, and whether a deploy is at work: then the
undo keeps away. After an undo every look and every
deploy stops with "What main says was undone", until a pull request changes the image or the function's own settings (not `on`
or the limits of the stop: to take the feed off meanwhile, start the workflow with the step stop). To take the undo itself back
there is no switch: a version that was undone comes back only as part of a change.

A deploy first waits up to 20 minutes for another run that has deployed and is still at work. If that one takes longer, the deploy
stops, and all its jobs are run again.

A rehearsal is a pull request that does nothing but add one more name to `live-aws.json`, with the next number and the digest that `image` has there:

```json
"rehearsal": { "number": 1, "digest": "sha256:…" }
```

Its deploy makes a real new version of the same program: one setting more, `REHEARSAL`, which the program does not read. One thing is
made up: the arrival test and the undo take the probe's news, which did arrive here, for missing. So the arrival test needs its full ten
minutes and is red; everything after that is real, also the test after the undo. Without `UNDO` `on` nothing is moved. Real
trouble in between is still found and acted on as always. Where something was made up the log says "This is rehearsal 1 of the undo", and
the watcher files that apart from real failures.

With `"fails": "deploy"` beside those two, the deploy itself is the red one. It stops on purpose once the pointer has moved, before it
asks as a stranger (the site keeps those answers, and right ones do not fit a red deploy). Here one thing is made up too: that this is
reason enough to go back, though strangers get the right answers. The arrival test runs only after the undo then, and is real. This kind
shows whether GitHub passes on what a red deploy wrote down (`began`): without that no red deploy is undone. If it does not, the undo is
skipped, and the new version of the same program stays until the second pull request; the looks until then are filed as real failures.
Here the deploy asks nobody. Only the undo does, so without it a version that is really wrong would not be noticed in that run.

Do not start any job of a rehearsal's run again: `probe` and `arrived` would make it up once more, and the deploy refuses. Then a second
pull request takes the name out again: its deploy makes a newer version and moves the pointer to it, which shows that releases go on
after an undo. Until then every look is red, so do both in one sitting. A deploy refuses a rehearsal whose number is deployed already,
that is for another image or that comes with any other change, so one that was forgotten cannot have a real release taken back. What
neither kind shows: that the undo recognises an answer that is really wrong. Only the tests do.

It cannot help when the fault is not in the function's version: the table, the secret, the webhook, the address. If one of those breaks
during a deploy it may go back for nothing; the run is red then and says so. And it goes back one
step only.

## What it costs (AWS's price pages, read on 1 December 2026)

| | Price read | A month |
|---|---|---|
| Lambda | 0.20 per million requests, 0.0000166667 per GB-second; 1 million requests and 400,000 GB-seconds free each month | 0 below the free amounts. The day's stop limit, 300,000 calls, is about 9 million in a month at most |
| DynamoDB, 15 read and 15 write units | 0.00013 per read unit-hour, 0.00065 per write unit-hour; 25 and 25 free, and 25 GB | 0 within the free units |
| Four alarms, and the two about refused calls, which count four alarm metrics | 0.10 per alarm metric; 10 free | 0 within the free ones, else at most 0.40 for the two |
| Logs | 0.50 per GB; 5 GB free | 0 |
| SSM parameter (standard) | free; Automation 0.002 per step | 0, a fraction of a cent when the stop fires |
| EventBridge, AWS's own events | free | 0 |
| **Total** | | **about 0**, if nothing else in the account uses the same free amounts |

The free amounts are per account. US East prices where the page shows no London price.

## Steps of the owner, in this order

They are written into the release's windows B to D.

1. **Before the merge:** check in Service Quotas → AWS Lambda → "Concurrent executions" (London) that the account has at least
   105. AWS always keeps 100 unreserved, so reserving 5 needs 105 or more. A new account may have 10, and then AWS refuses to
   reserve 5; ask for more (free). This account had 400 on 2 December.
2. In this repo, Settings → Environments → New environment `live-aws`. No required reviewers. Allow administrators to bypass:
   off. Deployment branches: selected branches, `main` only.
3. Run the AWS bootstrap with `run.sh` in AWS CloudShell as before, and `load_secrets.py` on the Mac. New: the role
   `gha-cloud-labs-live-aws`, the receiver's three roles (`live-receiver`, `live-stop`, `live-start-stop`) with their rights,
   the deny `live-aws-apart` on the 15 roles, two new denies in the workload boundary, the bucket's statements, the topic
   `live-aws-mail` and the budget `live-aws`.
4. In the console, SNS → Topics → `live-aws-mail` → Create subscription → Email, your address; confirm from the mail. Every
   look is red until one is confirmed. Billing → Cost allocation tags → activate `stack` (AWS takes up to a day).
5. Merge. Add the workflow: copy [deploy/workflow.yml](deploy/workflow.yml) unchanged to `.github/workflows/live-aws.yml` and
   push it. `test_workflows.py` holds both to the same rules and fails if they differ.
6. The secret for GitHub, a new one, never the one of any other receiver: on the Mac `openssl rand -hex 32 | pbcopy`. In the
   console, Systems Manager → Parameter Store → Create parameter: name `/live-receiver/github-secret`, Standard, SecureString, KMS
   key `alias/aws/ssm`, the value pasted.
7. Once webhook-platform's image with the function is merged and signed, a pull request here names it in live-aws.json, with
   `on` still `false`. Merge: the deploy starts by itself. This makes the function
   switched off, its URL, and everything else.
8. A pull request with `on` `true`; merge it, and run the workflow by hand, step `deploy`. `/live.json` answers.
9. **Rehearse the stop:** a pull request that sets `stop_after_requests_in_5_minutes` to 1; merge it. Open
   `/live.json` a few times. Within ten minutes the URL answers 429 and the mail is there. Then a pull request back to 50000;
   merge it, and run the workflow by hand, step `deploy`, which also puts it back on.
10. In GitHub, this repo → Settings → Webhooks → Add webhook: the URL that the deploy printed, followed by
    `hooks/github-cloud-labs`, `application/json`, the same secret, "Let me select individual events" → only "Workflow runs",
    SSL verification on. Then empty the clipboard: `pbcopy < /dev/null`.
11. Look that GitHub's first "ping" got 202.

## The owner's steps for the pointer (once)

Done in December 2026, when a deploy still waited for an approval.

1. Merge. The workflow live-aws starts and waits for your approval. Do not approve it yet.
2. In AWS CloudShell, in the account of the receiver, `run.sh aws`: one change, the receiver's role may also publish versions and
   make and move the pointer.
3. Approve live-aws. It creates the pointer, its address and that address's two rights, and changes the function only so that it
   publishes. It prints the new address.
4. In GitHub, this repo → Settings → Webhooks → the webhook of the AWS receiver → Payload URL: the new address, followed by
   `hooks/github-cloud-labs`. Nothing else, and the secret stays. Its next delivery has to get 202.
5. A pull request names the new address on the site. Once that is live, another one removes the old address (approve live-aws once more).

## What is not known yet

- Whether AWS checks `lambda:PublishVersion`, `CreateAlias` and `UpdateAlias` against the function's ARN as written. The deploy of
  the pointer shows it; if it is refused, the old address goes on answering, and the deploy can run again once the right is there.

- Whether AWS takes everything as it is written here: it is tested against a stand-in only. The first look shows it.
- Whether `live-refused-all` weighs a table that wrote nothing as none written (its metric math), whether the address counts its 429s in
  `Url4xxCount` and throttled calls in `Throttles`, and whether it and
  `live-refused-many` mail.
- Whether `live-errors` fires: no 5xx answer of the address has been seen to set it off yet. AWS's page of the URL's metrics does
  not name their namespace. On 30 December 2026 the account showed them under Lambda, and this function's requests in `AWS/Lambda`.
- Whether the account's Lambda concurrency allows 5 reserved (step 1).
- Whether the function needs the `kms:Decrypt` right with AWS's own SSM key; it is given, held to SSM and to that parameter.
- Whether EventBridge may start the Automation with the roles as written, and whether the alarm may publish to the topic; the
  rehearsal shows it.
- Whether Lambda says which account it acts for when it takes the function's role. That role trusts Lambda without such a
  condition; the stop's two roles have one, and the rehearsal shows whether SSM and EventBridge meet it.
- Whether AWS checks `lambda:Principal` on `AddPermission` and `cloudwatch:AlarmActions` on `PutMetricAlarm` as written, and
  whether the failed runbook's event carries `Definition` and `Status` as the rule expects. The first deploy and the
  rehearsal show it.
- Whether `cloudwatch:AlarmActions` also covers an alarm's OK and insufficient-data actions. The receiver's role may set
  alarms `live-*` only; if the key does not cover them, such an alarm could act on its own on those two states.
- Whether S3 also checks a write through an access point against the site's bucket. If not, the site's bucket would need a
  deny of its own in its bucket policy (the site's stack).
- Whether the zip stays the same byte for byte when GitHub's runner image gets another zlib. If not, one morning look turns red
  and the next deploy brings the same files again.
- Whether the budget costs anything: AWS charges for budgets beyond a number of free ones, and that price was not read.
- Whether the morning look stays green on an unchanged stack: AWS may give some values back in another form. The first mornings
  show it.
- GitHub's deliveries that fail while the function is off are lost until somebody sends them again.
