# cloud-labs

Part of the public portfolio of Luis Orozco.

Silent failures, made visible. The worst failures make no noise: a message handled twice, a total that drifts, a check
that passes for the wrong reason. The projects of this lab are built to catch them, on AWS, Azure and Google Cloud.
Nothing here counts as proven until a test that could have failed didn't.

This repo holds what the other projects stand on: how GitHub Actions gets short-lived access to the three clouds, the
checks of that access, a site that shows what was found, and the live feed behind its page `/live/`. The site and a
receiver of its own run on each of AWS, Azure and Google Cloud.

## The site

Built once, and served by three clouds:

- on AWS: https://d1uid3ba1puocj.cloudfront.net/
- on Azure: https://ashy-bush-02adbbb10.8.azurestaticapps.net/
- on Google Cloud: https://oplf-cloud-labs.web.app/ (Firebase Hosting, in a project of its own that has no billing)

Each gets the same bytes after a merge, with no second approval, unless its deploy is red or a newer merge takes its place; on Google the version moves from a preview to the live
address only once the preview answers with exactly those bytes.
[Claims and their proof](https://d1uid3ba1puocj.cloudfront.net/proof/) says which claims are proven, and by which test.
Its evidence is fetched again on Mondays by `import.yml`, which only offers a pull request of the App oplf-svg-import;
nothing changes until it is approved, and a skipped week shows on the page as evidence more than 7 days old.
[Live from GitHub](https://d1uid3ba1puocj.cloudfront.net/live/) shows what GitHub's scheduler and the pipelines of
cloud-labs did, and what they should have done and did not. Each copy's `/live/` reads no receiver but its own cloud's.

## What is watched

[watch.py](.github/scripts/watch.py) looks twice a day at what is wrong in this repository and keeps one issue open for each
problem: events that were lost, a deploy after which GitHub's message did not arrive, `once` not holding, a cloud or the domain not being what `main` says, a database open wider
than it has to be, a security notice about a package, a check that did not run, a resend of a lost event that is broken, any red
that it does not know, and an approval or a bot's pull request that has waited for more than a day. Of the workflow `repair`, which its
issues start, it also looks at the runs that its own App started, and at no stranger's: a red one is an issue of a kind that
starts no repair. It also looks at each of the newest 50 commits of `main`: one that
the owner did not approve, exactly as it was merged, is an issue that only the owner ends. It does the same for `webhook-platform`, from here, so that whoever can write
there cannot switch it off; there it begins after the last merge of 25 November 2026, since older ones were not squashed. An issue also says when GitHub has not started `webhook-platform`'s daily check for more than 3 days, or it is
switched off, when the newest run of its image build or of its daily check on `main` is red (one issue for each, until a later run is green), and when a file that ends up in the
image changed there more than 3 days ago and one of the three live receivers that runs it still names an older one. Tests, documents,
workflows and licence texts do not count. An issue that stays open gets a comment after 3 days and then every week, except one about something that waits for the owner, which has
its own comment each day. An issue about anything else closes when the same check is green again, never because
time has passed, and one that a person closed is not opened again for the same run. The kinds come from fixed sentences of our
own scripts, not from a model, and nobody's comment is read. It writes as the App oplf-svg-repair, whose only right is issues
and whose key only `main` can use, in the environment `watch`. If it stops
itself, the night run is red and opens an issue of its own. Not watched yet: the clouds' own alarms and the receivers' error
counts, which need new rights to read.

Calls that a receiver turns away below its automatic stop mail the owner on AWS and on Google Cloud (their READMEs). Azure has
no such mail. A wrong secret there is still found, by the morning's look for lost events: what GitHub has and the receiver
refused is not in its list, so that look, or the job proof after it, is red, up to about a day after the first refused event.
Strangers' calls below the stop are told to nobody there.

## What a change is asked

[LAWS.md](LAWS.md) sorts 164 laws of engineering by what can be done with them: 15 questions for the review of every change, the
laws that a test or the code holds and how far, and those that no code can pass or fail.

## What lives where

| Folder | What it is |
|---|---|
| [bootstrap](bootstrap) | How GitHub Actions gets short-lived access to AWS, Azure and Google Cloud, which identities there are and what each may do, where Terraform state lives, and the night run |
| [site](site) | The site, with its deploys to the three clouds and their tests |
| [live](live) | The receiver of GitHub's news of each run, for the Azure copy of `/live/`: webhook-platform on Azure Container Apps, in one container. Live since 3 December 2026 |
| [live-aws](live-aws) | The same receiver for the AWS copy: webhook-platform's function on AWS Lambda. Live since 3 December 2026 |
| [live-gcp](live-gcp) | The same receiver for the Google copy: webhook-platform on Cloud Run, with Firestore. Live since 4 December 2026, and destroyed with both Google projects by 14 February 2027 |
| [arena](arena) | A small copy of the platform on AWS that visitors may take down, to watch it come back. Deployed since 29 December 2026 and closed to visitors: only the owner can start a round. It stays through the night, with an automatic stop |
| [dns](dns) | The domain oplf.dev on Cloudflare: DNSSEC, the CAs that may issue for it, a name for each copy of the site, and the looks that no name dangles. Live. Its workflow, [dns.yml](.github/workflows/dns.yml), looks each morning and applies only after the owner's approval |
| [packages](packages) | The check of the scripts that try an update of the site's packages: each planted mistake has to be noticed, and the site built twice has to come out the same, byte for byte. Nothing runs an update by itself yet; the scripts are in [.github/scripts](.github/scripts) |
| [repair](repair) | A rehearsal of how the repair checks a fix, with fixes that a person wrote and no model. CI runs it on a pull request that changes what it rehearses |
| [nothing-left](nothing-left) | One empty thing per cloud that costs nothing, for the night to destroy. The code is here; nothing is built yet |
| [.github/workflows](.github/workflows) | What GitHub runs: the checks of a pull request, the sign-in test, the night run, the check of the costs, the site's deploy, the receivers' deploys, and the repair, switched off so far, which asks a model for a fix when a receiver has an error |
| [stacks.json](stacks.json) | Every stack, the clouds it is on, and whether it stays or is destroyed. The site's Google copy has no Terraform stack, so it is not listed there |

The receivers share nothing: each has its own secret, state, identity and data, and none reaches another cloud. Each
stays through the night like the site, and each has a budget of its own and a stop that needs no person: alerts on its
requests switch it off. The stop was rehearsed on each cloud; on Google it was set off by hand and through its alerts'
topic, not yet by the alerts themselves. [live](live) and [live-aws](live-aws) say what they cost; live-gcp does not
yet.

The night run compares the states with `stacks.json`, checks where each identity's rights end, and checks that the rules
on GitHub are still in place. It has code to destroy a stack that `stacks.json` says it should, and then to read that
stack's state, which must be empty. The first such stack, [nothing-left](nothing-left), is not built yet, so the night has
destroyed nothing. On Google it also checks that its identity is refused the Cloud Run services of the receiver's
project, and once the Google receiver's end date in `stacks.json` has passed, its night turns red until it is gone.

Every change to `main` needs an approval, and only the owner's account can merge it, no App. After
a merge the receivers on Azure and AWS deploy by themselves, since 30 December 2026, only while the variable `UNDO` is exactly `on`, with the automatic undo behind them; it takes back a bad new version of the program,
not every bad change. The site deploys by itself too, as an identity of its own on each cloud that may deploy the site and
little else. The receiver on Google, the domain and the arena deploy only after a second approval, in an environment with a
reviewer. Nothing is deployed from a pull request. The bootstrap itself is applied by hand, with `run.sh`.

## Who made it

I set the direction, design the checks, and decide about payments, deletions and access rights. Claude, an AI agent,
writes the code and tests under its own identity on GitHub. Since 28 December 2026 it also approves merges and deploys
from my account, on my instruction, and says so there.

## Licence

[Apache 2.0](LICENSE). Whoever passes it on must include [NOTICE](NOTICE). The code and fonts of others that the site
serves come with their own licences, at `/builds/third-party.txt` on both addresses.

The service icons in the blueprints are Amazon Web Services', Microsoft's and Google's, unchanged in
`site/pages/public/icons/`, and stay under their owners' terms, also listed in `/builds/third-party.txt`.
