# The live feed's receiver on Google Cloud

webhook-platform's receiver on Cloud Run in London, with Firestore, for the Google copy of the site (`https://<name>.web.app`).
It lives in the project showcase-live, where no tier of the night has any role, and is destroyed by 14 February 2027
(`bootstrap/stacks.json`).

- `live-gcp.json`: the signed image (by fingerprint and commit), on, the site's address, the two limits of the stop, and
  tearing_down, which lifts the delete protection of the database and the service before a destroy.
- `infra/`: the database `(default)` and its one index, the service `live-receiver` (0 to 1 copy, 1 vCPU, 512 MiB, image by
  fingerprint, public only while on), two alerts on its requests (5 minutes, a day), an alert on its errors, and the stop: the
  alerts publish to the topic `live-stop`, Eventarc starts the workflow `live-stop`, which makes the ingress internal. From the
  internet the service then answers 404, and nothing of ours runs. A stop that does not stop mails, never silently: the alert
  `live-stop-not-started` when the stop's message waits in Pub/Sub for more than ten minutes (Eventarc could not start the
  workflow), and `live-stop-failed` when an execution of the workflow ends other than succeeded. It makes no account and grants
  nothing: the bootstrap does (`bootstrap/gcp/showcase.tf`).
- Two mails about calls turned away below the stop, which stop nothing and say nothing when they close (`infra/stop.tf`).
  `live-refused-all` (look today): more than 2 answers of 401 in six hours and not one of 202 in twelve, as with a wrong secret;
  once in 12 hours at most. `live-refused-many` (no hurry): more than 500 answers of 4xx in an hour; once in 23 hours at most.
- `deploy/deploy.py`: look, apply, stop, start. Checks GitHub's signature of the image before it signs in to Google. Cloud Run
  takes no federated token directly, so each step becomes a service account of showcase-live: the look `live-look`, the rest
  `live-deploy`. After an apply that leaves the receiver on, it asks the receiver as a stranger: one delivery with a
  well-formed wrong signature (must be 401 `refused`) and one without (must be 400 `malformed`), with a key made in the run and
  no secret. It prints `ok`/`FAIL` lines that the site imports; a `FAIL` makes the job red.
- `deploy/once.py`: every look reads the claim `once` from Firestore as `live-look`: `seen` of each run and `about` of each
  delivery, and compares each run's count with the deliveries stored about it. It prints only `runs checked N,
  seen==stored N, mismatches N`; any mismatch makes the look red. `live-look` needs `datastore.entities.get` and
  `datastore.entities.list`, a custom role that the bootstrap gives. Where there is no database, or it holds no run, it says
  `once: nothing was checked: …`. That is red (`once was not counted`) only in the morning's look of a receiver that is on, so a
  first deploy and a rebuild can happen.
- Each morning's look reads four more fields of each run with the same account (repository, number, attempt, status): see below.
- `deploy/workflow.yml`: the workflow, which the owner copies to `.github/workflows/live-gcp.yml` unchanged.

Each morning's look also asks what `once` cannot see: a delivery that never got into the database
([lost.py](../bootstrap/scripts/lost.py)). It takes from GitHub's public API every run of cloud-labs that finished in the last 30 days
and more than an hour ago, and looks for each in the database, as completed or with a newer attempt. It prints
`lost: runs at GitHub N, stored N, missing N` and is red if one is missing, or if GitHub or the database did not answer.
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
([proof.py](../bootstrap/scripts/proof.py)), with the identity that can only look, reads the database until each of those runs is there,
for five minutes at most, and says how many were healed and which. It is red when one did not arrive, when that cannot be told, and
on the third morning with a loss within seven days, also when all arrived: the software does not settle that alone. Where nothing is
asked, because `RESEND` is off, the look is red as before. It is red too, and the run named, where the receiver had answered
`not stored`: it was up and could not keep what it was sent, so the event being there now does not settle it.

After a deploy that leaves the receiver on, the jobs `probe` and `arrived` look whether what GitHub really sends still gets in
([arrived.py](../bootstrap/scripts/arrived.py)): the first starts `probe.yml`, a workflow that does nothing, and the second waits up to
ten minutes until that run stands in the receiver's public list, up to its end. If it does not, the two other receivers are asked.
Red with "the new version should not stay" means that GitHub's message reached another receiver and not this one. If the deploy
changed the receiver, put the image in `live-gcp.json` back with a pull request, and approve its deploy; if not, look at the webhook and
its secret. Any other red does not show for sure that the new version is at fault, and says why. To test again, start the job `probe`
again, not `arrived` alone. The step `start` is not followed by this test: only the next morning's look sees what is missing then.
Nothing is undone by itself.

On again after a stop: the workflow live-gcp with start (a person approves it), once the last five minutes and the last day
hold fewer requests than the limits.
