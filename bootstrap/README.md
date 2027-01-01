# GitHub Actions bootstrap

One Terraform stack per cloud, run once by a person from that cloud's own Cloud Shell. Together they let GitHub Actions
reach AWS, Azure and Google Cloud with short-lived tokens and no stored keys, and give Terraform a place to keep state.

| | AWS | Azure | Google Cloud |
|---|---|---|---|
| How to run it | `run.sh aws`, [runbook](aws/RUNBOOK.md) | `run.sh azure`, [runbook](azure/RUNBOOK.md) | `run.sh gcp`, [runbook](gcp/RUNBOOK.md) |
| Region | `eu-west-2` | `uksouth` | `europe-west2` |
| GitHub is trusted through | an IAM OIDC provider | a federated credential on each identity | a workload identity pool and provider |
| Identities | 17 IAM roles | 19 managed identities | 16 exact subjects, no service accounts |
| State | S3 bucket, one prefix per repo | storage account, one container per repo | Cloud Storage bucket, one prefix per repo |
| Kept apart from what the repos deploy by | IAM paths, denies and the bucket's own policy | a resource group of its own | a project of its own |
| Resources created | 150 | 115 | 59 |

Account, subscription and project ids are inputs at run time. None of them is in this repo. Budgets are not part of
these stacks, except the live feed's own on each cloud, and the arena's on AWS.

## Identities

Every repo has three. Each one trusts a single, literal OIDC subject, in the form that carries GitHub's permanent
owner and repo ids and ends with the branch.

| Tier | Used by | Can do |
|---|---|---|
| `plan` | jobs in the `plan` environment, without approval | Read configuration and its own repo's state |
| `apply` | jobs in the `production` environment, after approval | Deploy, but not administer |
| `destroy` | the nightly job, in the `nightly-destroy` environment | Read configuration, delete, and update its own repo's state |

GitHub lets only `main` into these environments, and the clouds trust nothing else. So no code gets a cloud token before
it has been approved into `main`.

`cloud-labs` has one more, in the environment `cost`: it [reads costs and nothing else](#the-identity-that-reads-costs).

[subjects.json](subjects.json) is the list that all three stacks read:

```text
repo:oplf-svg@228823995/webhook-platform@1469384538:environment:plan:ref:refs/heads/main
repo:oplf-svg@228823995/webhook-platform@1469384538:environment:production:ref:refs/heads/main
repo:oplf-svg@228823995/webhook-platform@1469384538:environment:nightly-destroy:ref:refs/heads/main

repo:oplf-svg@228823995/k8s-platform-lab@1469385215:environment:plan:ref:refs/heads/main
repo:oplf-svg@228823995/k8s-platform-lab@1469385215:environment:production:ref:refs/heads/main
repo:oplf-svg@228823995/k8s-platform-lab@1469385215:environment:nightly-destroy:ref:refs/heads/main

repo:oplf-svg@228823995/ai-ops-agent@1469385344:environment:plan:ref:refs/heads/main
repo:oplf-svg@228823995/ai-ops-agent@1469385344:environment:production:ref:refs/heads/main
repo:oplf-svg@228823995/ai-ops-agent@1469385344:environment:nightly-destroy:ref:refs/heads/main

repo:oplf-svg@228823995/event-pipeline-lab@1469385472:environment:plan:ref:refs/heads/main
repo:oplf-svg@228823995/event-pipeline-lab@1469385472:environment:production:ref:refs/heads/main
repo:oplf-svg@228823995/event-pipeline-lab@1469385472:environment:nightly-destroy:ref:refs/heads/main

repo:oplf-svg@228823995/cloud-labs@1469385611:environment:plan:ref:refs/heads/main
repo:oplf-svg@228823995/cloud-labs@1469385611:environment:production:ref:refs/heads/main
repo:oplf-svg@228823995/cloud-labs@1469385611:environment:nightly-destroy:ref:refs/heads/main
```

A plan stops if a subject has a wildcard, the older form without ids, another repo's name, or the wrong ending for its
tier. A pull request from this repo can ask GitHub for an OIDC token, if its workflow says so, but no cloud takes it: its
subject ends in `pull_request` and its own branch, and a job that names an environment does not start, because GitHub
compares the rule for branches with `refs/pull/<number>/merge`.

### The branch at the end

By default, GitHub's subject of a job in an environment does not say which branch the job is from. Azure looks only at
the issuer, audience and subject, so there only the environment's own branch rule would keep other branches out. If that
rule were lost, or GitHub made the environment again without it, any branch could become any of the three.

So each repo has a subject template of its own, `repo`, `context`, `ref`, and every subject ends with the branch. Then
all three clouds compare it exactly, and a lost rule opens nothing. AWS and Google Cloud look at the branch a second
time, as a claim of its own. If the template is lost, GitHub writes a subject that no cloud knows, so everything is
refused and nothing is open. No other template makes a trusted subject out of a token from another branch.

The template belongs to a repo, and only its owner or someone with write access to Actions can set it. This shows it,
for every repo, without a sign-in:

```bash
for r in $(jq -r 'keys[]' subjects.json); do curl -s "https://api.github.com/repos/oplf-svg/$r/actions/oidc/customization/sub"; done
```

### What each tier can do

| | AWS | Azure | Google Cloud |
|---|---|---|---|
| `plan` | `SecurityAudit`, `ViewOnlyAccess` and a few more reads, account-wide | `*/read` on the repo's resource group, minus the known reads of keys, settings, logs and costs | get, list and getIamPolicy on a list of resource types, project-wide |
| `apply` | `PowerUserAccess`, plus IAM roles that must carry a permissions boundary | Contributor on the repo's resource group but not over the group itself, plus grants of 35 named roles to service principals | 33 service roles, plus grants of 11 named roles, and what containers on Cloud Run print |
| `destroy` | The `plan` reads, plus delete actions | The `plan` reads, plus `*/delete` on the repo's resource group | The `plan` reads, plus delete on the same types |

No tier can change this trust, hand out administrator rights, touch the state storage or another repo's state, create
sign-in keys or passwords for an identity, buy commitments, accept the terms of a model or of the marketplaces of AWS and
Azure, change a flat-rate plan of CloudFront or read billing data.

Models are paid by the call. On AWS no tier can call one, a workload only those in [models.json](models.json), and the repair's identity one (below). On Azure
one can only be called where somebody has set it up, no tier can do that, and `apply` may register only the twelve providers
that are needed. On Google Cloud no pipeline can turn a service on or off. `run.sh` turns on those in
[services.json](gcp/services.json), and none of them sells models.

So that its night run has a second opinion about what is left, `destroy` of `cloud-labs` may also see which resource
groups there are on Azure, and search the whole project on Google Cloud. No other identity may.

On Google Cloud, `apply` may read what containers on Cloud Run print, in two views of the logs. They keep a script from
seeing too much by mistake. They are no wall against `apply`, which may change views and send logs elsewhere.

### The identity that reads costs

A night run should also say what the day has cost. The three tiers may read no costs at all, so this is for an identity
of its own: only for `cloud-labs`, only on `main`, in the environment `cost`. Its subject stands in
[cost.json](cost.json) and not with the others, because whatever stands there gets a state to write to, and may list the
names of all states.

| | AWS | Azure | Google Cloud |
|---|---|---|---|
| It may | `ce:GetCostAndUsage` | ask Cost Management for a sum | list and read the tables of one dataset |
| Everything else | is denied by its own policy | was never given | was never given |
| What it sees | the costs of this account | the costs of the subscription | what Google's billing export writes: every project of the billing account |

It can read no state, no configuration and no logs, and start nothing. On Azure it has a role of its own, because the
built-in Cost Management Reader may also see every resource group and open support requests. On Google Cloud the export
goes into the bootstrap project, where no pipeline has a project role: in the other one, `apply` may read every dataset
and `destroy` may delete it. The identity has no tier there, so nothing that is given to a tier reaches it.

Costs only arrive after a person has switched them on once: AWS's Cost Explorer in the account that pays, "Azure
charges" in a billing profile if there is one, and Google's billing export into the dataset `billing_export`. Google
fills in no past for a dataset in London. AWS charges 0.01 USD for each question.

An empty dataset answers like a full one, so on Google the check also asks when the table of the standard export last
changed. Its next run is red if that was before the start of the day three days ago (UTC), so after 72 to 96 hours without a
change, or if there is no such table. It looks only when `cost` runs: after a push to `main` that touches `bootstrap/` or
`cost.yml`, or when somebody starts it. It says only fresh, stale, missing, denied or not known: the table is named after the
billing account.

### The domain's identity

The domain's zone on Cloudflare (`dns/` in cloud-labs) keeps its Terraform state in the AWS bucket, under `cloud-labs-dns/`. Its
role, `gha-cloud-labs-dns` ([aws/dns.tf](aws/dns.tf)), trusts only a job of cloud-labs in the environment `dns`, on `main`,
whose subject stands in [dns.json](dns.json). It may read and write that state and release its lock, and nothing else of AWS:
Cloudflare's token, a secret of `dns`, does the rest. cloud-labs' plan role may read that state, for the look before each
apply. The bucket's policy keeps the role to its state, the plan role to reading it, and the night and the apply out of it.
It is not on Azure or Google Cloud. `github_checks.py` holds the environment `dns` to these rules: a person approves every job,
and only `main`.

### The undo's identity

`gha-cloud-labs-undo` ([aws/undo.tf](aws/undo.tf)) takes a bad release of the AWS receiver back without a person
([undo.py](../live-aws/deploy/undo.py)). It trusts only a job of cloud-labs in the environment `undo`, on `main`
([undo.json](undo.json)). It may read the pointer of the one function and move it, and nothing else, so it can choose among what
earlier deploys left there and bring nothing new. That is why `undo` has no reviewer, and `github_checks.py` is red if it has
one. It works only while the owner has the variable `UNDO` on `on`.

Azure has one of its own, `id-gha-cloud-labs-undo` ([azure/undo.tf](azure/undo.tf), [undo.py](../live/deploy/undo.py)), for the same
environment and the same subject. It may read the app of the receiver and its versions and switch an earlier one on. It cannot switch
one off, change the traffic, the app or a secret, or delete anything: tried on 28 December 2026, Azure refused all five. Azure
has no condition for which version, so whoever got hold of it could also bring back an older one: that is the script's part.

### Coming back after a stop for cost

While the owner has the variable `RESTART` on exactly `on`, the receivers on AWS and Azure are switched on again by themselves
after the automatic stop for their cost: the workflows `live-aws-restart` and `live-restart`
([after_stop.py](scripts/after_stop.py), [live-aws/deploy/restart.py](../live-aws/deploy/restart.py),
[live/deploy/restart.py](../live/deploy/restart.py), and the conditions in [live-aws](../live-aws/README.md#the-stop) and
[live](../live/README.md#the-stop)). Neither has an identity of its own: each runs as its receiver's identity, in the
environment `live-aws` or `live`, and needs no right that the identity has not had. Take `RESTART` off `on` to hold the
receivers off. Google's receiver comes back only by hand.

### The repair's identity

`gha-cloud-labs-think` ([aws/repair.tf](aws/repair.tf)) asks a model for a fix when a receiver has an error
([repair.py](../.github/scripts/repair.py)). It trusts only a job of cloud-labs in the environment `think`, on `main`
([repair.json](repair.json)). It may call one model, Claude Opus 5.5, through AWS's EU profile from London, in one way, and
nothing else: the model may run in London or in an EU region. It reads nothing of the account and changes nothing. It is the only
identity of GitHub that may call a model, so it does not carry the guardrails, which deny all of them. What it could do in wrong
hands is spend money. The script sends at most 2.90 USD of work at a time and
counts what was started: 2 tries for one issue, 2 a day, 6 a month. Planted errors are not among these: they have 10 tries of
their own in 100 days, so about 29 USD more, and only the owner can start one. `think` has no reviewer. Another job opens the
pull request, with the key of an App that is only in `webhook-platform`, in the environment `repair`. Before any model is asked,
the job `ready` shows that this key is there and that its App may do that: without it, nothing is paid and no try is counted. By
itself it works only while the owner has the variable `REPAIR` on exactly `on`.

What is not paid for, and what waits:

- **Lost events** that the watcher reports are asked about only if the job `resend` of the morning's look shows that the receiver
  was up: a delivery that it answered 503 with its own `not stored`, or, the first time the job names a missing run, no single
  failed delivery of its end that was never sent again, as where the receiver took it and did not keep it. A short outage of the
  store or a secret that cannot be read gives the same `not stored`. While `RESEND` is off nothing shows this. The owner can start
  any issue by hand, also one that was spared.
- **Tries are kept back** for a release that was undone. Lost events use at most 1 of the 2 of a day and 4 of the 6 of a month.
- **An issue that is refused for the day or the month** gets the label `repair-waits`. In each run the watcher takes it off one
  issue, a release that was undone first and then the oldest, which starts the repair of the same issue again, so the 2 tries for
  one issue still hold. If `REPAIR` is off at that
  moment, nothing starts and the issue waits to be started by hand.

### The arena

The arena (`arena/` in cloud-labs) is a small copy of the platform that visitors may take down. Its roles are made here
([aws/arena.tf](aws/arena.tf)): one that `arena`, the environment of cloud-labs, deploys with after a person's approval
([arena.json](arena.json)), and eight that act for it, under a boundary of their own that holds nothing but the arena. The
bucket of its results is made here too: the deploy has no right on it, only the judge and the reset may add a round, and nobody
may write over one or delete one. A
CloudFront distribution stands in front of the door's address and signs what it sends; here too are the two rights by which it,
and only it, may call the door. Every other pipeline, the night's too, may only look at it, and no role that a pipeline makes
may do anything to it. By hand, and
not here: the SecureString `/arena/signing`, the confirmed subscription to the topic `arena-mail`, and the cost allocation
tag `stack`. A budget of 8 USD a month mails through that topic.

### The site's identity

The public site has an identity of its own on each cloud, which trusts only a job of cloud-labs in the environment `site`, on
`main` ([site.json](site.json)). [site.yml](../.github/workflows/site.yml) deploys in it, and nobody approves those jobs, so
this identity is kept to the site. On AWS and Azure it changes what exists and creates no resource (on Azure it may add the
web app's custom domain); on Google it may do what `site-deploy` may, which is to administer Firebase Hosting in the site's
own project.

The environment `site` has these rules: only `main` can use it, admin bypass off, no reviewer. In a new copy of this repo it
must exist first. Every deploy and every night run checks the rules of the environments named here, and is red without it.

| | AWS ([aws/site.tf](aws/site.tf)) | Azure ([azure/site.tf](azure/site.tf)) | Google Cloud ([gcp/showcase.tf](gcp/showcase.tf)) |
|---|---|---|---|
| It may | write and remove the site's files, change its two edge functions, empty the cache of its distribution, read their settings, and read and write its own state | take and replace the upload key of the static web app `cloud-labs-site`, add its custom domain, and read and write its own state | become `site-deploy`, which publishes to Firebase Hosting in the site's project |
| It may not | create or delete a resource, change the bucket's rules, the distribution or a certificate, use IAM, or touch another stack | write or delete the app or any other, so no new app and no paid plan; give a role; reach another state | anything else: it has no tier |

A first creation and a rare change (the bucket's rules, the distribution, a certificate, the app's settings, turning on
`Microsoft.Web`) stay with cloud-labs' `apply` identity, in `production`, after an approval. The look says when a plan needs
that; then `site.yml` is started by hand with `as-production` ticked, and the deploys to Azure and AWS wait for an approval.

## Before the first run

The environments `plan`, `production` and `nightly-destroy` must exist in all five repos first, and `cost` in
`cloud-labs`: only `main` can use them, admin bypass off, and a required reviewer for `production` and for no other. The
live feed's environments (`live`, `live-aws`, `live-gcp`) and the domain's (`dns`) must exist in `cloud-labs` too, and so must the
arena's (`arena`). `live-gcp`, `dns` and `arena` have a required reviewer. `live` and `live-aws` have none since 30 December 2026:
their deploys start by themselves after a merge, and `github_checks.py` is red if they have one. So must `site` ([above](#the-sites-identity)), with no reviewer. So must `watch`, `import` and `repair`, which hold the key of an App of GitHub and no cloud's identity, with no reviewer, because
the clock or an issue starts their jobs, and `undo` and `think`, with none either (above). Once one of them is named in a file here, every check of the rules, and so every deploy and every stop and start of a receiver, stops until it exists. If
a workflow names an environment that does not exist, GitHub creates it with no rules at all, from any branch. Every repo
also needs the subject template from above, `main` must need the check `ci` from everyone, and the repos must be public:
in a private repo of a free account, GitHub ignores the rules of an environment.

```bash
python3 scripts/github_checks.py environments
```

This reads GitHub's public API and must print `ok` five times. Every runbook starts with it. GitHub allows 60 anonymous
requests an hour per address and the check uses 48, so if a Cloud Shell is refused, run it on your own computer.

On AWS, not every kind of account can run this: see [Which account](aws/RUNBOOK.md#which-account).

## On a Mac

Once a Cloud Shell has made everything, `run.sh` also runs on a Mac with Apple silicon, signed in with the clouds' own
tools. There it only carries on what is there: in a wrong account it stops instead of beginning anew.

Whatever runs as a user of a Mac can use that user's sign-in. So it belongs into a user of its own, without administrator
rights, where nothing else runs.

| | |
|---|---|
| `RUN_TMP` | A folder for Terraform that only you can open. Without one, it makes one and removes it at the end |
| `RUN_CHECKED` | A file in a closed folder. If GitHub's side was right, that holds for an hour, for the same check and the same lists. Each look asks 48 questions, and GitHub answers 60 an hour to one address |
| `RUN_RESULTS` | A folder for a file that says how it went: the steps, the numbers of the plan, whether everything matches. No id, no name, nothing that a cloud answered. The folder must be yours alone to change |

## Secrets in GitHub

[load_secrets.py](scripts/load_secrets.py) stores what each bootstrap printed, as Actions secrets in every repo. They
are ids, kept as secrets so that GitHub hides them in public logs. It hides a value only in jobs that use the secret, so
give every job that talks to a cloud that cloud's ids, for example under `env`.

| | In the repo | In `production` | In `nightly-destroy` | In `cost`, only `cloud-labs` | In `site`, only `cloud-labs` |
|---|---|---|---|---|---|
| AWS | `AWS_ACCOUNT_ID`, `AWS_ROLE_ARN`, `AWS_STATE_BUCKET`, `AWS_WORKLOAD_BOUNDARY_ARN` | `AWS_ROLE_ARN` | `AWS_ROLE_ARN` | `AWS_ROLE_ARN` | `AWS_ROLE_ARN` |
| Azure | `AZURE_CLIENT_ID`, `AZURE_STATE_ACCOUNT`, `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID` | `AZURE_CLIENT_ID` | `AZURE_CLIENT_ID` | `AZURE_CLIENT_ID` | `AZURE_CLIENT_ID` |
| Google Cloud | `GCP_PROJECT_ID`, `GCP_PROJECT_NUMBER`, `GCP_STATE_BUCKET`, `GCP_WORKLOAD_IDENTITY_PROVIDER` | | | `GCP_COST_PROJECT_ID` | `GCP_SITE_PROJECT_ID` |

A job gets the identity of its environment: `apply` in `production`, `destroy` in `nightly-destroy`, the one that reads
costs in `cost`, and `plan` in `plan`, which has no secrets of its own and gets those of the repo.

## Testing the sign-in

[sign-in.yml](../.github/workflows/sign-in.yml) runs on `main` whenever this folder has changed, and by hand. It signs
in to each cloud as this repo's `plan`, and [check_sign_in.py](scripts/check_sign_in.py) tries what that identity may
and may not do. It must be able to look around and to read its own state. It must be refused when it creates something,
writes state, or reads what belongs to another repo or to the bootstrap, on AWS when it asks for another role, and on
Google Cloud when it wants to act as a service account or change who has access.

On AWS and Google Cloud only a file that exists can show who may open it. Both say that a file is missing to everyone
who may list the bucket, whatever they may open. So as long as a repo has no state, its line says `nothing there`.

Nothing is changed, even if a right turns out to be too wide: every write is a dry run, a validation, a question about a
permission, or the replacement of a file that does not exist. The log is public, so it shows the script's own words and
error codes only.

This tests `plan`. `apply` and `destroy` are first used by a repo's own workflows.
[cost.yml](../.github/workflows/cost.yml) tests the identity that reads costs in the same way, with
[check_cost.py](scripts/check_cost.py): it must be able to ask for a cost, and it must be refused everything else. It
throws the answer away. As long as nobody has switched the costs on, its first question fails, and that is right.

[test_workflows.py](scripts/test_workflows.py) checks, on every pull request, that no workflow of this repo gives a
token to a job outside of the four environments.

## If the nightly destroy stops

GitHub's clock is set for 02:17 and 04:17 UTC for the night, and 06:41 UTC for the site's look. From 26 to 30 November
it started the night between 10:16 and 15:35 UTC, and the look between 15:47 and 19:41 UTC; it may also drop a start. It
also turns off scheduled workflows in a public repo after 60 days without activity, and its documentation does not say
what counts as activity. Four things catch that, and the second only when somebody runs it:

1. **Before an apply.** The apply job runs `github_checks.py schedules <repo>` before it asks for cloud access, and
   stops if the nightly destroy is off, has never run, failed, or last ran over 36 hours ago, or if `main` has had no
   commit for 50 days. A stack can only be created when its destroy is known to work and has at least ten nights left.
   Other repos get the script by checking out this one at a pinned commit.
2. **By hand.** The same command without a repo name covers all five. No workflow runs it.
3. **Each night**, for this repo: its job for GitHub is red once `main` has had no commit for 50 days.
4. **Budget alerts** on each cloud are the last line. They send email and do not stop spending.

```bash
python3 scripts/github_checks.py schedules
```

## The night run of this repo

[nightly-destroy.yml](../.github/workflows/nightly-destroy.yml) runs as `destroy`, when GitHub's clock starts it. The
clock is set for 02:17 and 04:17 UTC for the night, and 06:41 UTC for the site's look. From 26 to 30 November it started
the night between 10:16 and 15:35 UTC, and the look between 15:47 and 19:41 UTC; it may also drop a start.
[night.py](scripts/night.py) signs in, checks that this identity cannot create anything or become `apply`, and compares
the states it finds with [stacks.json](../stacks.json), which names every stack, the clouds it is on, and what the night
does to it: `destroyed`, or `stays` with the reason why. A state that is not in the list means that something was
deployed which nobody declared, and the run fails, so no other stack can be deployed until that is settled. It looks at
the names of the states only: what was made without one, or by hand, is for the budget alerts.

A stack that the night should destroy has its Terraform in `<name>/infra/<cloud>`, or `<name>/infra` for one cloud, and
that folder's backend must set the very place of its state, so a folder of the same name that is something else, such as
a receiver whose state is out of the night's reach, is not destroyed from. The night also gives Terraform that place
itself. The night installs the pinned Terraform, inits with the state it found, runs `terraform destroy` as `destroy`,
and lists the state again: the stack is destroyed only when nothing is left in it. Terraform's own words are not
printed, because they name accounts and resources; the log says which step failed, or how many resources are left. The
first such stack is [nothing-left](../nothing-left).

It also looks at GitHub, without any identity ([night_github.py](scripts/night_github.py)): whether the environments
of all five repos, their subject templates and the protection of `main` are still as they should be. That notices a
rule that is gone, and cannot prevent it. It is the only thing that sees a lost reviewer of `production`, because no
token says whether a person has approved. A deploy of the site looks at the same rules of this repo right before it
asks for a token. How many have to approve a pull request, GitHub shows to administrators only, so nothing here can
look at that.

The same job looks whether the [watcher](../.github/scripts/watch.py) still runs: its workflow is on, and its clock has
started a run that ended green in the last 36 hours. The watcher opens an issue for everything else, but cannot tell that
it has stopped itself. If it has, the night run is red and opens its own issue, without the watcher's App or key. The
site's deploys do not wait for that: each looks at its own cloud's job of the night. `github_checks.py schedules` without a
cloud does need the whole night to be green. The job also warns when `main` has had no commit for 50 days: at 60, GitHub
switches off every clock of the repo, the night run's and the watcher's together.

## Rules for project code

- **Init** with `-lockfile=readonly`, always. Terraform also installs providers that only the state names, and the
  destroy identity can write state. The lock file needs checksums for every platform it is used on:
  `terraform providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_arm64`.
- **Plan** on `main`, in the `plan` environment, with `-lock=false`: the plan identity cannot write the lock. A pull
  request cannot be planned, so read the plan before you approve the apply. Give `id-token: write` only to jobs in one of
  the environments, and never in a workflow that `pull_request_target` or `workflow_run` starts.
- **State** goes under the repo's own name: key `<repo>/...` on AWS, container `<repo>` on Azure, prefix `<repo>/...` on
  Google Cloud. Keep secrets out of state.
- **AWS roles and policies** use `path = "/workload/"`, and roles set `permissions_boundary` to the
  `AWS_WORKLOAD_BOUNDARY_ARN` secret. On EKS use Pod Identity, because pipelines cannot add OIDC providers.
- **Azure resources** go into the existing `rg-<repo>` group, read as data. Set `resource_provider_registrations =
  "none"`, `principal_type = "ServicePrincipal"` on role assignments, and turn off key sign-in where a service has it:
  `plan` cannot read account keys. Terraform writes an empty state on Azure as soon as it finds none, which `plan` may
  not do, so plan the very first time without the backend, as [deploy.py](../site/deploy/deploy.py) does.
- **Google Cloud access** is granted on the resource itself. Only the roles in `grantable_roles` can be granted on the
  project. Set `user_project_override = true` and `billing_project` to the project you deploy into, and use the
  credentials file from the auth action, which renews its ten-minute tokens.
- **Nightly destroy** lives in `.github/workflows/nightly-destroy.yml` and uses the `nightly-destroy` environment. Merge
  it a day before the first apply, so that it has run once.
- **Destroying** needs `terraform state rm` first for things that vanish with their parent but cannot be removed by a
  delete permission: S3 bucket settings, Azure subnet associations, Google Cloud IAM members, node pools and router NAT.
  If that is not enough, pass `destroy_extra` and run the bootstrap again.

## The agents' identity

Coding agents write to GitHub as a GitHub App, through
[as_agent.py](scripts/as_agent.py), which gets a token for one repo and one hour at most, gives it to one command, and
prints neither the token nor the App's key.

| The App may | It may not |
|---|---|
| Push branches and open pull requests | Change settings, rules, environments or secrets |
| Read checks and runs | Approve a deployment |
| Merge what has been approved | Approve its own pull request |
| Change workflow files, since 30 December 2026 | |

The token that as_agent.py gets does not carry the right to change workflow files: it asks for the others by name. A separate
tool on the Mac, which is not in this repo, asks for that right for one push, after fixed checks.

`main` needs one approval from someone other than whoever pushed last, and a new push cancels earlier approvals. So
everything the App proposes, a change to a workflow file too, has to be approved from another account. Suspending the App stops everything that is written as the App.

This limits an agent only where it runs without a person's sign-in: no `gh` login, no GitHub credential in another program,
and no signed-in browser that it can drive. Since 28 December 2026 that is no longer so for one agent: on the owner's
instruction it approves merges and deploys in the owner's browser, from the owner's account, and says so there. For it, the
table is a limit of the App and not of the agent.

[drill_identity.py](scripts/drill_identity.py) tries it, on the Mac, with the App's key:
- It asks GitHub for the App's own rights, which must be exactly those that as_agent.py asks for and the right to change
  workflow files, which as_agent.py never asks for.
- With the agents' token, it first reads main, which is allowed, so that a refusal later is not only a broken token.
- It then tries to read main's protection, to list the repo's secrets and those of `production`, and to write a workflow
  file on a branch of its own. Each try counts only if GitHub answers 403 and says that the App has no right to it (a 404
  can also mean that nothing is there). The branch is deleted again.

The App's key is only in the Mac's Keychain, so no job on GitHub's machines can run the drill.
On 5 December 2026 (22:17 UTC) in `cloud-labs`, the App had the rights that as_agent.py asks for and no more, and GitHub
refused all four tries. It has not been run since the App got the right to change workflow files.
Not tried yet: approving its own pull request, and merging one that nobody approved. That needs a pull request that is
green and harmless if merged.

## Known limits

- An approved `apply` is trusted with the workloads. Within the limits above it could also leave access behind for
  someone else: an AWS workload role that trusts another account, an Azure identity federated elsewhere, a Google Cloud
  grant to an outside member. Nothing stops that except reading what you approve.
- On AWS and Google Cloud, every identity of the three tiers can list the names of all files in the state bucket, but
  can open only its own repo's.
- The repos share one AWS account and one Google Cloud project for what they deploy. There, one repo's `apply` or
  `destroy` can reach another repo's resources, though never its state. On Azure each repo is confined to its own group.
- Whoever may search on Google Cloud sees the configuration of everything in the project. That is `destroy` of
  `cloud-labs`.
- Everything rests on `main`. If its protection were lost, whoever may push to it could become `plan`, `destroy` and the
  identity that reads costs, and could deploy the receivers on Azure and AWS, which ask nobody. Not `apply`, which still asks a
  person. The night run notices it.
- `plan` sees what a service returns as configuration: environment variables, Cognito client secrets, alarm recipients,
  and on Google Cloud the project's access list, which holds sign-in names. What is on `main` can print it, and job logs
  are public. Keep secrets in a secret store.
- On Google Cloud, `apply` can run workloads as any service account in the project. The [runbook](gcp/RUNBOOK.md) takes
  Editor away from the default one first, and has a check to repeat, because another service may bring its own.
- Keys managed by Microsoft, Amazon and Google encrypt the state. Customer keys would add a fixed monthly cost.
