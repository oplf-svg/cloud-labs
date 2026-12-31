# The live feed

GitHub tells [webhook-platform](https://github.com/oplf-svg/webhook-platform) about every run of this repo's workflows, signed,
within seconds. webhook-platform keeps each delivery once and gives the site's page `/live/` the 50 newest runs as `/live.json`.
This folder is where that runs: Azure, UK South, always on.

It is the one stack that stays through the night. GitHub does not send a delivery again by itself, so the receiver has to be up
when GitHub sends. So everything here is kept apart from the night, and held in by a stop that needs no person.

## What it is

| Part | What | Size |
|---|---|---|
| `ca-live` | One app, one replica, one container: webhook-platform's API (`POST /hooks/github-cloud-labs`, `GET /live.json`, the only port on the internet, HTTPS only), which runs the worker (one row per run) in the same process (`PLATFORM_WORKER=inside`). A worker that breaks stops the process, and Azure starts it again | 0.25 vCPU and 0.5 GiB, the smallest Azure takes (it refuses 0.125 for a container) |
| `job-live-migrate` | webhook-platform's migration, by hand | the same, while it runs |
| `job-live-roles` | webhook-platform's program `roles`, from the same image: as the server's Entra administrator it makes the roles and the database, as the migration the app's rights. By hand | the same, while it runs |
| `job-live-once`, `job-live-lost` | webhook-platform's programs `once` and `lost`, from the same image, each morning (below: how it is watched) | the same, while it runs |
| `psql-live-…` | PostgreSQL 18, B1ms, 32 GB. Microsoft Entra ID only, no password. Reached over the internet with TLS; its firewall holds one rule, Azure's own for "any Azure service", kept so by `deploy.py` (below: what that opens) | Azure's free year |
| `kv-live-…` | Key Vault, roles only. Only `feeds-json`, made empty, which the owner writes over | |
| `log-live` | Logs, at most 0.1 GB a day, kept 30 days | |
| `alert-live-requests-five-minutes`, `alert-live-requests-day`, `ag-live-stop`, `logic-live-stop` | The automatic stop | |
| `alert-live-errors`, `ag-live-mail` | A mail when the app answers with errors | |
| `alert-live-stop-failed` | A mail through `ag-live-mail` when the stop ran and failed, or left the API on the internet | |
| `alert-live-stop-gone` | A mail through `ag-live-mail` when `logic-live-stop` is switched off or deleted (activity log, free) | |

Every program runs `ghcr.io/oplf-svg/webhook-platform` by its fingerprint, named with its commit in [live.json](live.json). Before
each look and deploy, `gh attestation verify` has to show that webhook-platform's `image.yml` built and signed it from `main` at
that commit. Until webhook-platform has such an image, `image` is `null` and only the environment, the logs, the vault and the
database exist. With an image, `on` in live.json decides whether the app is on the internet: it is made switched off, so that its
firewall, its tables and its roles exist before it starts.

## Apart from the night

- Its own resource group, `rg-cloud-labs-live`, and its own state container, `cloud-labs-live`, both made by the bootstrap
  ([bootstrap/azure/live.tf](../bootstrap/azure/live.tf)). The identities of the night have no right on either, and the night lists
  only the container `cloud-labs`.
- Its own identity, `id-gha-cloud-labs-live`, which trusts one subject: a job of this repo in the environment `live`, on `main`.
  No job there needs an approval (since 30 December 2026): only the merge into `main` does. It may do in its own group what
  the apply identities may do in theirs, and nothing elsewhere.
- [stacks.json](../stacks.json) declares it as staying, on Azure only.
- [test_live_apart.py](../bootstrap/scripts/test_live_apart.py) fails if the night could ever see or touch it.
- A newer push to `main` ends the older runs of `live.yml` whose deploy has not begun, and an older run stops before any
  sign-in once a newer one exists ([superseded.py](../.github/scripts/superseded.py)).

A deploy that a merge started runs only while the variable `UNDO` is exactly `on`; else it is red, changes nothing, and a person can start the workflow `live` by hand, step `deploy`.

## The stop

Azure bills each request that reaches a container app, also with one replica, and its costs arrive hours late. So:

1. **Automatic, within minutes.** More than `stop_after_requests_in_5_minutes` requests to the API in five minutes (checked every
   minute), or more than `stop_after_requests_in_a_day` in a day (checked every hour), fire an alert. Its action group starts
   `logic-live-stop`, which acts as `id-live-stop` (made by the bootstrap: it may read and change the container apps of this
   group, nothing else). It makes the API's ingress internal and
   lets the API scale to 0. The owners of the subscription get a mail. The Logic App does nothing when the alert says it is over.
2. **By hand:** the workflow `live`, step `stop`: the same. It asks for no approval. Whoever has write access to the repo can start it.
3. **On again by hand:** the workflow `live`, step `start`, or step `deploy`, started by hand by whoever has write access. A merge does
   not switch it on: a deploy that a push started stops, red, when the receiver is off and `live.json` says on. The look names what a
   deploy changes, path by path: `body.properties.configuration.ingress.external` means that it turns the API on again.
   Both refuse to switch it on, and change nothing, while the last five minutes or the last day hold more requests than
   `live.json` allows, or while one of the two alerts does not read `Healthy`: an alert that is still fired does not call the
   stop again. When either cannot be read, they refuse as well. They do not say which of these it is, because job logs are
   public: look in Azure Monitor. A fired alert has to resolve first, and Azure's documentation says it does after three checks
   without the reason for it. The day's alert is checked every hour ([stop.tf](infra/stop.tf)), so for that one this takes
   hours. The step `start` also refuses while `live.json` says on false. The morning look, and a deploy's look that gets past
   its plan, print one line, `The start check`, once there is an image; it never turns a look red.

   **If an alert never reads `Healthy`** (none of this is proven on Azure):
   - An alert that was deleted (Azure Monitor no longer lists it): merge `on: false`: that deploy skips the check, and
     Terraform makes what is gone. It does not touch an alert that is there and only stuck. Then merge `on: true`: the deploy
     that this merge starts is red, because a merge does not switch on what is off. Then run `live`, step `deploy`, by hand.
     A new alert may have no status until its first check.
   - Last resort, with `live.json` on true, in the portal: give `ca-live` ingress from anywhere and a minimum of one replica,
     then run `live`, step `start`, which skips the check when the receiver is fully on. The automatic stop may not work while that alert is stuck: watch the
     requests until it reads `Healthy`.
4. **On again by itself,** only while the variable `RESTART` is exactly `on`: the workflow `live-restart` looks every four
   hours ([deploy/restart.py](deploy/restart.py), [after_stop.py](../bootstrap/scripts/after_stop.py)) and does what `start`
   does: on, the database's firewall put right, then it asks as a stranger. It does so only if all of this holds:
   - `live.json` says `on`, the API is off the internet and may scale to 0, and Azure does not show the app as stopped.
   - **The stop was for the cost.** The newest version of the app is one without a replica, it came after one with a replica,
     and it was made while a run of `logic-live-stop` switched the API off, which is also when the app was changed last. Shortly
     before that run the requests were above a limit of `live.json`. The run ended at least an hour ago. Azure keeps runs for
     90 days.
   - **Nobody stopped it by hand:** no run of the step `stop` since those requests began (a run that a person started counts as
     one unless its title says `step deploy` or `step start`), and Azure's Activity Log, read from a day before then, shows
     nobody changing or stopping the app but the stop's own identity and, within runs that GitHub lists, the deploy identity,
     and nobody starting `logic-live-stop` themselves. A
     log that cannot be read, or does not show the stop's own change, leaves it off. **For a stop that has to hold, use the
     workflow's step `stop`, or set `RESTART` to `off`.**
   - It is quiet, as for `start`: the requests of the last five minutes and of the last day are within the limits, and both
     alerts read `Healthy`. A fired alert can take hours; until then the runs wait.
   - No deploy or switch of the workflow `live` is at work or queued.
   - No run of the last 24 hours began to switch it on, also one that broke off.
   - No release was undone that `main` still names.

   The alerts, their action group and `logic-live-stop` have to be switched on and as `live.json` says, before it switches on
   and again after. A stop that arrives while it switches wins: it is off again. It is also off again, and the run red, if the
   automatic stop is then not as it should be. A run that only waits, or leaves it off, is green and says why in one line.
   After a try that did not work, the runs of the next 24 hours are red while it is off, so that the watcher sees it. After
   that it looks again as above: a try that broke before it changed the app may be repeated; one that changed it leaves it off
   until a person switches it on with the step `start`. Where it is on and a stranger does not get the right answers, the runs
   stay red until the answers are right or a person has run `start` or `deploy`. A run is red too when Azure refuses to show
   what these conditions need.
5. **A stop that failed is not silent.** The mail of step 1 says only that the stop was started. If `logic-live-stop` runs and
   fails, for example because `id-live-stop` may no longer change the app, the app is locked, or Azure refused the change, the
   API is NOT off: `alert-live-stop-failed` (failed runs of the Logic App, more than 0 in five minutes, checked every minute)
   mails the owners through `ag-live-mail`, which only mails and never starts the stop again. Then run the workflow `live`, step
   `stop`. The Logic App tries its change again only on 408, 429 and 5xx, at most four times, 5 to 45 seconds apart (Azure's
   default), and gives it five minutes in all: a refusal fails the run at once, a change that hangs after five minutes. A change
   that Azure took is then read back (`check`): the Logic App reads `ca-live` every 15 seconds, for at most ten minutes, until
   Azure has finished the change, and the run fails unless Azure finished it (`Succeeded`) and the ingress is no longer
   external. So a stop that "succeeded" but left the API on the internet mails too, through the same alert.
   **The stop itself switched off or deleted:** then RunsFailed stays at 0, because nothing runs. `alert-live-stop-gone`, an
   activity log alert (free), mails the owners within minutes when `logic-live-stop` is disabled or deleted. It watches only
   those two operations, never a write, so a deploy that changes the Logic App does not mail; a deploy that has to make it
   again deletes it first and mails once, which is right, since for those minutes there is no stop. **What it does not see:** a
   write that sets the Logic App to Disabled (the activity log does not say what a write changed), and an action group whose
   address for the Logic App is no longer valid (Azure keeps no count of such calls), and the alerts and action groups
   themselves switched off or deleted (`alert-live-requests-*`, `alert-live-stop-failed`, `alert-live-stop-gone`, `ag-live-stop`,
   `ag-live-mail`): watching their deletes as well would mail on every deploy that has to make one of them again. The morning
   look sees all of these as a change against `main` and turns red, so they are found within a day, not minutes.
6. **The budget,** 10 a month on the group, mails the owners at 80 % spent and at 100 % expected. It stops nothing.

Two watches that stop nothing: more than two answers with an error (5xx) in 15 minutes mail the owners (`alert-live-errors`), and
each morning the workflow `live` looks once by itself and turns red if what is live is not what `main` says (also when it is
switched off) or if the database's firewall holds anything but its one rule. Either way: run `live`, step `start`, which
puts the firewall right again. It refuses while `live.json` says on false, and while the receiver is off and not quiet; so does a
deploy by hand in the second case. Then wait until it is quiet. Or deploy with `live.json` on false (merge it, or run step
`deploy` by hand when `main` says it already): that puts the firewall right too, and leaves the receiver off. GitHub does not send again what failed in the meantime.

Every look also reads the claim `once` ([deploy/once.py](deploy/once.py)). The database takes only Azure's own addresses, so a
runner of GitHub's cannot ask it, and its firewall is not opened for that. Instead the job `job-live-once` counts beside it every
morning at 07:08 UTC, 15 minutes before the look: webhook-platform's own program, signed in with an Entra token as the role
`id-live-look`, which may only read `inbox (feed, state, body)` and `runs (repository, run_id, attempt, status, seen)` (the job
`roles` makes it).
For each run it counts the worker's `seen` against the done deliveries of GitHub's feeds about it, writes `runs checked N,
seen==stored N, mismatches N` to its log in Azure, and fails on any mismatch and, depending on the image, where it found no run. The look only reads the job's runs: red when the
newest one that ended did not succeed, or is older than 26 hours, and also when there is no job or no run of it that ended
(what nobody counted does not pass as held). The three numbers stay in Azure's log, which the look's
identity may not read; the job runs for seconds a day, so it costs nothing worth counting.

**The look before a deploy stops for this too**, also on a failed job, because it cannot tell a mismatch from a count of an
empty database. After an empty or restored database: wait until the first run has arrived (`/live.json` shows it), then in the
portal `job-live-once` → Run now, or wait for its run at 07:08 UTC; then run the deploy again. Only where nothing can have been
counted yet, with no job or no run of it that ended, the look says so and goes on, so a first deploy stays possible.

**When a bad image broke the job `once` itself**, its failure also blocks the deploy that would repair it. The way out, never
tried: save `az containerapp job show --name job-live-once --resource-group rg-cloud-labs-live --query properties.template
--output yaml`, in it replace the digest after `@` with the last good one from the history of [live.json](live.json), and start that one run with `az containerapp
job start --yaml` and the same name and group (the portal cannot change one run). Then deploy, before the job runs again at 07:08
UTC. A real mismatch still fails.

Each morning's look also asks what `once` cannot see: a delivery that never got into the database
([lost.py](../bootstrap/scripts/lost.py)). It takes from GitHub's public API every run of cloud-labs that finished in the last 30 days
and more than an hour ago, and looks for each in the list that the receiver shows to everyone, `/live.json`
([deploy/shown.py](deploy/shown.py)), as completed or with a newer attempt. It prints
`lost: runs at GitHub N, stored N, missing N, not seen N` and is red if one is missing, or if GitHub or the receiver did not answer.
Every check of the morning is made, also after a red one, and each reason has its line.

The list holds the 50 newest runs, and none of a fork's pull request. A run that it would not show is `not seen`: not red, and never
called stored. A runner cannot read the database itself, so the whole comparison runs beside it, as for `once`: the job
`job-live-lost` runs webhook-platform's program `lost` every morning at 07:12 UTC, as `id-live-look`. It asks GitHub the same
question as `lost.py`, by the same rules, reads `accepted-losses.json` from `main` at each run, and looks for each run in the table
itself, a fork's too. It writes `lost: runs at GitHub N, stored N, missing N` and the numbers of the missing runs to its log in
Azure, and fails when one is missing or when it could not tell. The look that the clock starts reads only whether its newest run
succeeded, and is red if not, if that run is older than 26 hours, or if there is none. So a red look does not say which of the two
it was, or which runs: the job's log in Azure does, and no issue keeps their numbers. The look before a deploy does not read this
job. It asks GitHub without a token, which answers 60 questions an hour for one address, and Azure's addresses are shared: a
morning may be red only because GitHub refused.

**When a run is missing:** find it by its number under Actions, and look at why its delivery failed (the repository's settings,
Webhooks, Recent deliveries). GitHub does not send it again by itself, and keeps the button "Redeliver" for 3 days. Later, start the
run again if that does no harm (GitHub allows it for 30 days): that is a newer attempt, and its delivery repairs the row. If neither
is possible, a pull request adds `{"run": …, "attempt": …, "why": "…"}` to
[bootstrap/accepted-losses.json](../bootstrap/accepted-losses.json).
Until one of the three, each morning is red, for as long as the list would show the run: after 50 newer ones it is only `not seen`.
While the receiver is off the internet each morning is red too, because nobody can tell.
A run that only `job-live-lost` misses keeps the look red for 30 days after it ended, or until one of the three.

**Asking GitHub again by itself.** While the variable `RESEND` is exactly `on`, the job `resend` of this workflow runs
[resend.py](../bootstrap/scripts/resend.py) with the token of an App that may do webhooks only. It asks GitHub to send a failed
delivery again for a run that the morning look proves missing (here only one that the receiver's list would show), at most 150 a morning, the oldest first and two seconds apart, and only
while the receiver takes what GitHub sends now: the first it asks for, and every 20th, has to be shown as taken before it goes on. It
stops asking after 8 minutes, and says how many are left. It does not ask for a delivery that GitHub's list shows as sent again, nor in a
later attempt of a run, and one such job of this cloud runs at a time. That is not "once" for certain: a resend that GitHub does
not list yet can be asked for again. That does no harm: the receiver knows a delivery by the SHA-256 of its body, not by its ID,
and answers a repeat with "already here" (GitHub promises the same ID, not an identical body).

**Whether it arrived.** For a loss that it passes on, the look is not red. The job `proof` of the same run
([proof.py](../bootstrap/scripts/proof.py)), with the identity that can only look, reads the receiver's list until each of those runs is there,
for five minutes at most, and says how many were healed and which. It is red when one did not arrive, when that cannot be told, and
on the third morning with a loss within seven days, also when all arrived: the software does not settle that alone. Where nothing is
asked, because `RESEND` is off, the look is red as before. It is red too, and the run named, where the receiver had answered
`not stored`: it was up and could not keep what it was sent, so the event being there now does not settle it.

A `Failed` of `job-live-lost` is from before that request. It is over only where every run that ended since the job last succeeded
(an hour earlier, to be sure) is in the receiver's list: then nothing is left that it could have missed. A job that did not succeed
on more than two days of the last seven is never settled so. Else it stays red until the job's next morning. After a busy day the list, with its 50 runs, cannot show that.

After a deploy that leaves the receiver on, the jobs `probe` and `arrived` look whether what GitHub really sends still gets in
([arrived.py](../bootstrap/scripts/arrived.py)): the first starts `probe.yml`, a workflow that does nothing, and the second waits up to
ten minutes until that run stands in the receiver's public list, up to its end. If it does not, the two other receivers are asked.
Red with "the new version should not stay" means that GitHub's message reached another receiver and not this one. If the deploy
changed the receiver, put the image in `live.json` back with a pull request, whose deploy starts by itself; if not, look at the webhook and
its secret. Any other red does not show for sure that the new version is at fault, and says why. To test again, start the job `probe`
again, not `arrived` alone. The step `start` is not followed by this test: only the next morning's look sees what is missing then.

### Undo

While the variable `UNDO` is `on`, the job `undo` ([undo.py](deploy/undo.py)) follows every deploy, and no person approves it. If the
new version answers strangers wrongly three times in a row, or if GitHub's message about a run reached another receiver and not this
one, while this run's own had still arrived here, it switches the version that answered before this deploy on again. Azure then
switches the new one off, and the arrival test runs once more. A missing message alone switches nothing where the receiver kept
turning calls away as the arrival test began: that test says so and is red. In doubt it does nothing, and the red job is for a person. Its identity
can switch an earlier version on and nothing else ([undo.tf](../bootstrap/azure/undo.tf)).

It goes back only where that is safe. An older image knows only the tables of its own time, so the look and the deploy compare the files
in webhook-platform that make them, at the commits of both images, and say in the log, before anything changes, "the undo can go back to the version
before it", or why not. If not, a bad release leaves the undo red and the version where it is.

Azure's own record of the app still names the undone version, and any later change of the app, also of its scale, would bring that one
back. So after an undo every look, every deploy and the step `start` stop with "What main says was undone", until a pull request
changes the image or the app's own settings. The step `stop` always works, and so does the automatic one: both take the receiver off the
internet, and it stays off until that pull request is deployed. An undo that broke off after it began to switch counts the same; one
that is red and changed nothing blocks nothing. What was undone
is read from what Azure has switched on and from what the jobs of this workflow did, so if GitHub does not answer, a deploy stops too.

A deploy first waits up to 20 minutes for another run that has deployed and is still at work. If that one takes longer, the deploy
stops, and all its jobs are run again. Rehearsed on the real receiver on 28 December 2026: the undo switched the version before on again by itself
([run](https://github.com/oplf-svg/cloud-labs/actions/runs/52372882642)), and the next deploy went on from there.

A rehearsal is a pull request that does nothing but add one more name to `live.json`, with the next number and the digest that `image`
has there:

```json
"rehearsal": { "number": 1, "digest": "sha256:…" }
```

Its deploy makes a real new version of the same program, with one setting more, `REHEARSAL`, which the program does not read. One thing
is made up: the arrival test and the undo take the probe's news, which did arrive here, for missing. So the arrival test needs its full
ten minutes and is red; everything after that is real, also the test after the undo. Where something was made up the log says "This is
rehearsal 1 of the undo", and the watcher files that apart from real failures.

With `"fails": "deploy"` beside those two it is the deploy that is red. It stops on purpose once the new version answers, before it asks as
a stranger, and that is taken for reason enough to go back, though strangers get the right answers. A deploy refuses a rehearsal that was deployed already,
that comes with any other change, that is for another image, or after which the undo could not go back.

Do not start any job of its run again, and do not start the step `stop` meanwhile. Then a second pull request takes the name out again:
its deploy makes a newer version, which shows that releases go on after an undo. Until then every look is red, so do both in one
sitting. What a rehearsal does not show: that the undo recognises an answer that is really wrong, and that a stop after an undo is still
known as one. Only the tests do.

The address that starts the Logic App carries a signature. Whoever has it can only switch the API off. It is in the state and in
the action group, which this repo's identities that look and deploy can read, and nobody else's.

## The database

**Microsoft Entra ID only.** The server takes no password at all (`passwordAuth` off) and has no administrator login with one.
Every program signs in as the identity that it runs as, with an Entra token for `https://ossrdbms-aad.database.windows.net` as
its password and the identity's name as its role; the token comes from Container Apps at run time (`IDENTITY_ENDPOINT`), and
`PLATFORM_DATABASE_IDENTITY` names the identity. Nothing secret is in any setting, the plan, the state or the vault, which holds
only the feeds file. `deploy.py` refuses any plan with a password, an administrator login or a connection string with a password
in it, and a test reads every file of the stack for one.

- `id-live-admin` is the server's Entra administrator, and only the job `job-live-roles` acts as it: in the database `postgres` it
  makes the roles of the other two and the database `platform`, and in `platform` lets the migration make tables and the app
  use the schema. Nothing else of ours can act as it.
- `id-live-migrate` owns the tables: the job `job-live-migrate` makes them, and the job `job-live-roles`, as this identity,
  gives the app its rights on them.
- `id-live-app` is the app's identity and its one role. The API runs the worker in its own process, so they share it, with what
  both need: keep and read the inbox, conflicts, runs and
  totals, add orders; never delete, never touch the migration's own table. So the API may also do what only the worker did
  (add orders, change totals), and the worker what only the API did (keep deliveries): the price of one app.
- `job-live-roles` is webhook-platform's own program `roles`, from the same image as the app, by the same fingerprint; what
  it does stands in webhook-platform. Each part signs in with a token of its own identity, and no token is ever printed.

The database is reached over the internet, with TLS (`verify-full`). Its firewall starts closed, and `deploy.py` keeps it at one
rule, `azure-services` (0.0.0.0, Azure's own way of saying "any Azure service"): after each deploy (also one that broke off) and each
`start`, waiting while Azure is busy, and it removes any other rule, also one made by hand. The look says whether it is so.

**What that firewall is worth, plainly:** it keeps out the internet at large, and lets in every computer in Azure, also other
customers' (Microsoft says so of this rule). It could not be narrower: without a network of its own the app goes out from addresses
that Azure shares among its customers, 161 of them in 156 ranges on 2 December 2026, so no list of rules names the app alone. The
owner chose this rule that day. What still guards the database: it takes no password at all, only a Microsoft Entra token of one of
the live feed's identities, which only our programs can get; every connection is TLS that checks the server's certificate; and its
roles are the three of the live feed, each with what it needs. Whoever reaches the port can try to sign in, and cannot.

**How to close it:** a network of our own, with the environment and the database in it and no public endpoint on the database
(PostgreSQL's "private access", a delegated subnet and a private DNS zone). Azure then bills two standard public addresses (7.30 a
month together), a standard load balancer (about 18.25) and the zone (0.50): about 26 more a month (Microsoft's price list, UK
South, 1 and 2 December 2026). The environment and the database would be made again for it, because neither can move into a
network later. Not done, for that cost.

## What it costs (Microsoft's price list for UK South, read on 1 December 2026, 20:46 to 20:48 UTC; Container Apps' four prices read again in Microsoft's Retail Prices API on 2 December, 15:29 UTC, unchanged)

| | Price read | A month |
|---|---|---|
| The app, 0.25 vCPU and 0.5 GiB, one replica, idle | 0.000004 per vCPU-second and per GiB-second idle; 180,000 vCPU-s and 360,000 GiB-s free a month | 5.72 (7.88 if the free amount does not count against idle time) |
| Each `/live/` page kept open all month | active vCPU 0.000034 per second while it is asked | up to about 4 |
| Four metric alerts, one time series each | 0.10 per time series a month | at most 0.40 |
| Key Vault, about 5,000 reads a month | 0.03 per 10,000 | about 0.02 |
| Logs, at most 0.03 GB a day | 2.88 per GB beyond 5 GB a month free for the whole billing account | 0, at most 2.60 if others use the free 5 GB |
| Logic App, a few runs; a stop reads the app back at most 40 times, so at most about 85 actions | about 0.0002 per action | about 0 (at most about 0.02 a stop) |
| One activity log alert (`alert-live-stop-gone`) | free | 0 |
| PostgreSQL B1ms | 0.019 an hour | 0 in the free year (offered to this subscription), then 13.87 |
| Its 32 GB | 0.133 per GB-month | 0 in the free year, then 4.26 |
| **Total** | | **about 6 to 8 in the free year, then about 24 to 26** |

The worker asks the database once in 5 seconds (`PLATFORM_LOOPS=1`, `PLATFORM_PAUSE_MS=5000`), so that the replica stays below
Azure's idle limits (under 0.01 vCPU and under 1,000 bytes a second received). That is expected, not measured: the first week's
costs in Cost Management show it. The free amounts are per subscription; no other container app uses them today. Each page kept
open adds up to 4, and there is no limit to visitors. A flood that stays under both stop limits all month
brings at most about 9 million requests, about 3 USD, and counts the replica as active, about 14 more.

**What a network of our own would cost:** a Consumption environment in our own network is billed a standard load balancer
(0.025 an hour, 18.25 a month) and a static public address (0.005 an hour, 3.65 a month), and the database's private DNS zone
0.50: about 22.40 more each month. That is why there is none.

The budget is 12 a month in the subscription's currency, set for 0.25 vCPU: one container, the API running the worker (6 to 8
expected). When the free year ends, about 24 to 26, so the budget goes to 30 then. A flood under both stop limits could reach about
23 in its month: the budget mails, the stop limits it.
Microsoft's price list also has a meter "Environment Management Hour" (0.10 an hour, from 1 November 2026); Microsoft's pages say
it is for dedicated plans, private endpoints and planned maintenance, and that a Consumption-only environment costs nothing by
itself. This stack uses none of those. The first bill shows whether that holds.

## Steps of the owner, in this order

1. **Before the merge:** in this repo, Settings → Environments → New environment `live`. No required reviewers. Allow
   administrators to bypass: off. Deployment branches: selected branches, `main` only. (Every deploy and the night check that
   it is there, and are red until it is.)
2. Merge.
3. Add the workflow: copy [deploy/workflow.yml](deploy/workflow.yml) unchanged to `.github/workflows/live.yml` and push it.
   `test_workflows.py` holds both to the same rules and fails if they differ.
4. Run the Azure bootstrap with `run.sh` as before, and `load_secrets.py` on the Mac. New: the group, the identity of the live feed,
   `id-live-stop`, the budget, the container, and Microsoft.KeyVault and Microsoft.Logic among what pipelines may turn on.
5. Actions → live → Run workflow → `deploy`. This makes the vault and the database.
6. The secret for GitHub, on the Mac: `openssl rand -hex 32`, kept only in the clipboard. In the portal, the vault `kv-live-…` →
   Access control → give yourself "Key Vault Secrets Officer" → Secrets → `feeds-json` → New version, value
   `{"feeds":[{"name":"github-cloud-labs","shop":"github","scheme":"github","secrets":["<the secret>"]}]}`. Then take the role away
   again. A deploy never writes over it.
7. Once webhook-platform's image for the feed is merged and signed, a pull request here names it in live.json, with `on` still
   `false`. Merge: the deploy starts by itself and makes the app switched off, the jobs and the stop, and sets the database's firewall to its
   one rule. If Azure says that an app may not read the vault yet, run the deploy again in ten minutes: new
   rights take a while.
8. In the portal: `job-live-roles` → Run now (the roles and the database); when it has succeeded, `job-live-migrate` → Run now
   (the tables); then `job-live-roles` once more (the app's rights on the tables). Then a pull request with `on` `true`; merge
   it, and run the workflow by hand, step `deploy`: the app starts. After an image that brings a new table: `job-live-migrate`, then `job-live-roles`.
   `job-live-roles` also makes the role `id-live-look` and gives it its columns, for `job-live-once`, which then counts every
   morning by itself. Where the live feed was there before that job (December 2026): after the apply that makes it,
   `job-live-roles` → Run now once; then `job-live-once` → Run now, and its log in Azure shows the three numbers.
   The job `job-live-lost` came later (December 2026), with an image that has the program `lost`: after the apply that makes it,
   `job-live-roles` → Run now once (it gives `id-live-look` two more columns); then `job-live-lost` → Run now, and its log shows
   the line `lost:`. Before that the job fails, and the next look is red. No migration is needed.
9. **Rehearse the stop:** a pull request that sets `stop_after_requests_in_5_minutes` to 1; merge it. Open `/live.json`
   a few times. Within minutes the API is off the internet and the mail is there. Then a pull request back to 50000; merge it,
   and run the workflow by hand, step `deploy`, which also puts it back.
10. In GitHub, this repo → Settings → Webhooks → Add webhook: `https://<the address that the deploy printed>/hooks/github-cloud-labs`,
    `application/json`, the same secret, "Let me select individual events" → only "Workflow runs", SSL verification on. Then empty
    the clipboard: `pbcopy < /dev/null`.
11. Look that GitHub's first "ping" got 202, and that `/live.json` answers.

## What is not known yet

- Whether Azure takes everything as it is written here: it is tested against a stand-in only. The first look shows it.
- Whether the programs trust the database's certificate (`SSL Mode=VerifyFull`) with the roots in webhook-platform's image.
- Azure does not take 0.125 vCPU per container (the first deploy, 2 December 2026): each takes 0.25 now. If cost matters, webhook-platform
  runs both programs in one process instead.
- Whether the morning look stays green on an unchanged stack: Azure may give some values back in another form (letter case, empty
  parts of the Logic App). The first mornings show it, and the code is changed to match.
- GitHub turns off a schedule after 60 days without activity in the repo; the night's own check watches that for cloud-labs.
- Whether refused requests are billed, and the price of the alerts.
- Whether Azure takes PostgreSQL 18 with the interface of 2024-08-01; if not, the first deploy says so, and a newer one is needed.
- Whether Container Apps gives a job `IDENTITY_ENDPOINT` as it gives an app (Microsoft's page names apps; the first run of `job-live-roles` shows it).
- Whether Azure takes the Entra administrator with the interface of 2024-08-01 right after the server is made (if it says the
  server is busy or does not know the identity yet, run the deploy again), and whether it needs anything of the directory for it
  (Microsoft's pages name none).
- Whether Azure's Entra functions answer in the database `postgres` as the job expects; the first run shows it.
- Whether the stop's identity needs more than its three rights to change an app; the rehearsal shows it.
- Whether `alert-live-stop-failed` mails when the Logic App fails: tested against a stand-in only, until its rehearsal (a lock
  on `ca-live` that refuses the stop's change, a run of the Logic App, the mail, the lock taken away).
- Whether the read back (`check`) fails a stop that left the API on: tested against a stand-in only, until its rehearsal (the
  Logic App's change set by hand to one that keeps the API on, a run, the mail, a deploy that puts the Logic App back).
- Whether `alert-live-stop-gone` mails when the Logic App is switched off: until its rehearsal (Disable, the mail, Enable).
- Whether Azure answers the look before a return (`live-restart`) as it is written here: tested against a stand-in only. Where
  it answers otherwise in one of these, the receiver stays off: which of the stop's identity's two ids Azure records, that each
  change of the replicas makes a new version, that the right of the identity on the resource group is enough to read the
  Activity Log (the role includes the action; Microsoft does not say it of this query), and that the log shows the stop's own
  change.
- **Where it answers otherwise in one of these, the receiver could come back after a stop by hand:** that the Activity Log shows
  the portal's Stop button and every change by hand, and that nothing comes into it later than an hour. Until a rehearsal has
  shown it, do not rely on the portal for a stop that has to hold: use the workflow's step `stop`, or set `RESTART` to `off`.
- GitHub's deliveries that fail while the API is off are lost until somebody sends them again; a morning check of lost deliveries
  needs a new right of the App and comes later.
