# The live feed

GitHub tells [webhook-platform](https://github.com/oplf-svg/webhook-platform) about every run of this repo's workflows, signed,
within seconds. webhook-platform keeps each delivery once and gives the site's page `/live/` the 50 newest runs as `/live.json`.
This folder is where that runs: Azure, UK South, always on.

It is the one stack that stays through the night. GitHub does not send a delivery again by itself, so the receiver has to be up
when GitHub sends. So everything here is kept apart from the night, and held in by a stop that needs no person.

## What it is

| Part | What | Size |
|---|---|---|
| `ca-live-api` | webhook-platform's API: `POST /hooks/github-cloud-labs`, `GET /live.json`. The only part on the internet, HTTPS only | 0.25 vCPU, 0.5 GiB, 1 replica |
| `ca-live-worker` | webhook-platform's worker: one row per run | 0.25 vCPU, 0.5 GiB, 1 replica |
| `job-live-migrate` | webhook-platform's migration, by hand | the same, while it runs |
| `job-live-roles` | PostgreSQL's own image runs [roles.sql](roles.sql): what each program may do in the database. By hand | the same, while it runs |
| `psql-live-…` | PostgreSQL 18, B1ms, 32 GB, no address on the internet | Azure's free year |
| `kv-live-…` | Key Vault, roles only. The connections to the database, and `feeds-json`, made empty, which the owner writes over | |
| `vnet-live`, a private DNS zone | The network in which the programs reach the database | |
| `log-live` | Logs, at most 0.1 GB a day, kept 30 days | |
| `alert-live-requests-five-minutes`, `alert-live-requests-day`, `ag-live-stop`, `logic-live-stop` | The automatic stop | |

Every program runs `ghcr.io/oplf-svg/webhook-platform` by its fingerprint, named with its commit in [live.json](live.json). Before
each look and deploy, `gh attestation verify` has to show that webhook-platform's `image.yml` built and signed it from `main` at
that commit. Until webhook-platform has such an image, `image` is `null` and only the network, the vault and the database exist.

## Apart from the night

- Its own resource group, `rg-cloud-labs-live`, and its own state container, `cloud-labs-live`, both made by the bootstrap
  ([bootstrap/azure/live.tf](../bootstrap/azure/live.tf)). The identities of the night have no right on either, and the night lists
  only the container `cloud-labs`.
- Its own identity, `id-gha-cloud-labs-live`, which trusts one subject: a job of this repo in the environment `live`, on `main`. A
  person approves every job there. It may do in its own group what the apply identities may do in theirs, and nothing elsewhere.
- [stacks.json](../stacks.json) declares it as staying, on Azure only.
- [test_live_apart.py](../bootstrap/scripts/test_live_apart.py) fails if the night could ever see or touch it.

## The stop

Azure bills each request that reaches a container app, also with one replica, and its costs arrive hours late. So:

1. **Automatic, within minutes.** More than `stop_after_requests_in_5_minutes` requests to the API in five minutes (checked every
   minute), or more than `stop_after_requests_in_a_day` in a day (checked every hour), fire an alert. Its action group starts
   `logic-live-stop`, which acts as `id-live-stop` (made by the bootstrap: it may read and change the container apps of this
   group, nothing else). It makes the API's ingress internal and
   lets the API scale to 0. The owners of the subscription get a mail. The Logic App does nothing when the alert says it is over.
2. **By hand:** the workflow `live`, step `stop`, after the owner's approval: the same for the API, and the worker to 0 too.
3. **On again:** the workflow `live`, step `start`, or any deploy, after the owner's approval. The look names what a deploy
   changes, path by path: `body.properties.configuration.ingress.external` means that it turns the API on again.
4. **The budget,** 5 USD a month on the group, mails the owners at 80 % spent and at 100 % expected. It stops nothing.

The address that starts the Logic App carries a signature. Whoever has it can only switch the API off. It is in the state and in
the action group, which this repo's identities that look and deploy can read, and nobody else's.

## The database

Each program signs in as its own role: the API may keep what arrives and read the runs, and cannot see orders or delete anything;
the worker does the rest; the migration owns the tables. The passwords are made by Terraform while a run lasts and written to
Azure, never into a plan or the state. When `passwords` in live.json goes up, all of them are made again; then run
`job-live-roles` once, then `stop` and `start`, so that both programs start again with the new connections. Signing in with the
programs' own identities, without passwords, is the next change of webhook-platform.

## What it costs (Microsoft's price list for UK South, read on 1 December 2026)

| | A month |
|---|---|
| Two container apps, both idle, after the free grant | 13.61 |
| The worker counted as active, which it likely is: it asks the database several times a second | about 11 more |
| The private DNS zone | 0.50 |
| The two metric alerts | about 0.20 (from memory, not read) |
| PostgreSQL B1ms, 32 GB, backups | 0 in the free year (offered to this subscription), then 18.13 |
| Key Vault, Logic App, logs, traffic | about 0 at this volume |
| **Total** | **about 14 to 25, then about 32 to 43** |

A flood that stays under both limits all month brings at most about 9 million requests, about 3 USD, and the API counted as
active, about 11 more. Not counted here: what Azure itself puts into its own group for an environment with a network (a load
balancer and an address), which the budget on this group does not see either. The budget is in the subscription's currency.

## Steps of the owner, in this order

1. **Before the merge:** in this repo, Settings → Environments → New environment `live`. Required reviewers: you. Allow
   administrators to bypass: off. Deployment branches: selected branches, `main` only. (Every deploy and the night check that
   it is there, and are red until it is.)
2. Merge.
3. Add the workflow: copy [deploy/workflow.yml](deploy/workflow.yml) unchanged to `.github/workflows/live.yml` and push it.
   `test_workflows.py` holds both to the same rules and fails if they differ.
4. Run the Azure bootstrap with `run.sh` as before, and `load_secrets.py` on the Mac. New: the group, the identity of the live feed,
   `id-live-stop`, the budget, the container, and Microsoft.KeyVault and Microsoft.Logic among what pipelines may turn on.
5. Actions → live → Run workflow → `deploy`. Read the look; approve. This makes the network, the vault and the database.
6. The secret for GitHub, on the Mac: `openssl rand -hex 32`, kept only in the clipboard. In the portal, the vault `kv-live-…` →
   Access control → give yourself "Key Vault Secrets Officer" → Secrets → `feeds-json` → New version, value
   `{"feeds":[{"name":"github-cloud-labs","shop":"github","scheme":"github","secrets":["<the secret>"]}]}`. Then take the role away
   again. A deploy never writes over it.
7. Once webhook-platform's image for the feed is merged and signed, a pull request here names it in live.json. Merge, look,
   approve: this makes the programs and the stop. If Azure says that an app may not read the vault yet, run the deploy again
   in ten minutes: new rights take a while.
8. In the portal: `job-live-migrate` → Run now; when it has succeeded, `job-live-roles` → Run now.
9. **Rehearse the stop:** a pull request that sets `stop_after_requests_in_5_minutes` to 1; merge and approve. Open `/live.json`
   a few times. Within minutes the API is off the internet and the mail is there. Then a pull request back to 50000; merge and
   approve, which also puts it back.
10. In GitHub, this repo → Settings → Webhooks → Add webhook: `https://<the address that the deploy printed>/hooks/github-cloud-labs`,
    `application/json`, the same secret, "Let me select individual events" → only "Workflow runs", SSL verification on. Then empty
    the clipboard: `pbcopy < /dev/null`.
11. Look that GitHub's first "ping" got 202, and that `/live.json` answers.

## What is not known yet

- Whether Azure takes everything as it is written here: it is tested against a stand-in only. The first look shows it.
- Whether an environment with a network of its own costs anything more on Azure's side.
- Whether the programs trust the database's certificate (`SSL Mode=VerifyFull`) with the roots in webhook-platform's image.
- Whether refused requests are billed, and the price of the alerts.
- Whether Azure takes PostgreSQL 18 with the interface of 2024-08-01; if not, the first deploy says so, and a newer one is needed.
- Whether PostgreSQL's image has the roots for `verify-full` in the job `job-live-roles`, and whether Docker Hub lets it be fetched.
- Whether the stop's identity needs more than its three rights to change an app; the rehearsal shows it.
- GitHub's deliveries that fail while the API is off are lost until somebody sends them again; a morning check of lost deliveries
  needs a new right of the App and comes later.
