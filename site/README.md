# The site

A static site in English, Spanish and French, served by AWS and by Azure from the same build. Its recorder plays back
real test runs and exists twice, in React and in Angular. Both builds share one core without a framework and have to pass
the same browser tests.

| Folder | What it holds |
|---|---|
| `pages` | The pages (Astro), and their words in `src/text`. `src/live` is `/live/`: what the browser takes from GitHub's API, the clock's times from the workflow files, and a copy of GitHub's answer kept with the site (`copy.json`); `fixtures/github` holds GitHub's recorded answers for its tests. `src/arena` is `/arena/`, which plays the recorded rounds of the [arena](../arena): it is built only if there is a real one in `evidence/arena`. On the copy on AWS it also starts and watches a live round, but only while the arena says that it is open (`src/arena/door.ts`, `live.ts`). It reads at one address and starts at another, both in `packages/core/data/arena.json`: without the first it shows recordings only, without the second it offers no start. `?round=<name>` shows one round, `?show` presents three recordings. `ARENA_TRIAL=1` builds it with the made-up ones of `fixtures/arena` into `dist-trial`, for the tests |
| `packages/core` | The recorder's data, drawing and player, its look, and the real runs in `data/runs.json` |
| `packages/recorder-react`, `packages/recorder-angular` | The two builds, each a custom element |
| `scripts` | `import-runs.mjs` and `import-deploys.mjs` fetch the public logs of the sign-in test and of the deploys, `import-receivers.mjs` what each receiver's deploy saw when it asked its receiver as a stranger (nothing yet: the deploys do not ask until their own change comes), `import-live.mjs` renews the copy that `/live/` shows first, `import-repairs.mjs` reads what was seen to go wrong and what the software put right by itself into `evidence/repairs.json` for `/hands-off/`, `collect-builds.mjs` measures the builds and puts the licences of what others wrote beside them (`third-party.mjs`), `ask-osv.mjs` asks what is known about each package |
| `evidence` | What `/hands-off/` counts, and the rounds of `/arena/`: it counts all of them, and plays the newest of each attack that began. `scripts/fetch-arena.mjs` brings the new ones |
| `e2e` | The browser tests. `CHROME` says where Chrome is, if it is not where it is usually installed |
| `infra/aws`, `infra/azure` | One small Terraform stack per cloud |
| `deploy` | How it is built, deployed and checked |

```bash
npm ci             # in this folder
npm run dev        # both recorders, then the pages, at http://localhost:4321
./checks.sh        # everything that CI runs. Needs Chrome, and the Terraform that bootstrap/scripts installs
```

Rules: real recordings link to their run, examples are marked as examples, nothing counts as proven without a public
test, and no text may hold a name but the owner's, an account or a private address. French is typed with the signs of a
keyboard and set as it is printed (`pages/src/text/typeset.ts`), and a term has one translation
(`pages/test/translations.test.ts`). `npm test` checks what it can of that.

## Easy to use

Twenty laws of how people see and use a page, and what holds the site to each. `ease.ts` is [scripts/ease.ts](scripts/ease.ts): the
browser tests call it on every page, in each language, at 375 and at 1280 pixels. A law that no test can measure is judged by a
reader, who has not built the change, before it is merged. This table does not say that such a law is met. A part is what
`Part.astro` makes: `/proof/`, `/live/` and the notes have none, so how long they are is for the reader too.

| Law | What it asks | Held by |
|---|---|---|
| Aesthetic-usability | It looks as careful as it is | A reader |
| Hick | Few choices at once, one of them first | `ease.ts`: of the buttons that lead on, one at most is filled. How many choices are too many: a reader |
| Fitts | What is used is large enough to hit | `ease.ts`: menu, buttons, doors and the list of parts 44 pixels, any other link that is not inside a sentence at least 24 high |
| Jakob | It works like other sites | `ease.ts`: the way home is top left, in line with the page. The rest: a reader |
| Miller | Many things come in groups | `ease.ts`: a page of more than seven parts lists them before the first |
| Doherty | An answer within 0.4 seconds | Not measured yet |
| Proximity | What belongs together stands together | `ease.ts`: a part's heading is nearer to its own text than to the part before |
| Similarity | What works alike looks alike | A reader |
| Common region | A line or a frame holds a group | A reader |
| Visual hierarchy | The most important is seen first | `ease.ts`: h1 is larger than h2, h2 larger than h3 and than the text, h3 not smaller than the text |
| Progressive disclosure | First the short form, the rest behind a door | `ease.ts`: no part has more than four screens to read, pictures and closed doors not counted |
| Recognition over recall | Nothing has to be remembered from another page | A reader |
| Von Restorff | What differs is noticed | `ease.ts`: of the buttons that lead on, one at most is filled |
| Peak-end | The strongest moment and the end stay in mind | `arena.spec.ts`: the judge has the last word. The rest: a reader |
| Goal gradient | It shows how far it is to the end | A reader |
| Serial position | First and last are remembered | A reader |
| Tesler | What is hard is the site's work, not the visitor's | A reader |
| Postel | Take what comes, send only what is right | `live.spec.ts`: a hostile or unreadable answer from GitHub breaks nothing |
| Occam | Nothing that could be left out | A reader |
| Feedback | It says what it is doing, and what went wrong | `live.spec.ts`: it says when it asked, when it was refused and when it asks again |

## Where it runs

| | AWS | Azure |
|---|---|---|
| Served by | CloudFront, from a private S3 bucket in London | Static Web Apps, settings in Central US |
| Plan | Free flat-rate plan: no overage charges | Free plan: overage cannot be bought |
| When the allowance is used up | AWS may slow it down | More cannot be bought. What visitors get then, [Microsoft's page](https://learn.microsoft.com/en-us/azure/static-web-apps/quotas) does not say |
| A flood of made-up addresses | [edge.js](infra/aws/edge.js) turns them all into one, which CloudFront keeps, so the storage is asked about it once a day per place | Counts towards the allowance |
| Headers and file types | AWS's own security headers policy | [staticwebapp.config.json](deploy/staticwebapp.config.json) |

It stays on at night, as [stacks.json](../stacks.json) says. It has no forms, no sign-in, no cookies, no server and no
secrets. `/files.txt` lists every file with its SHA-256, so anyone can compare what they get:
`curl -s https://HOST/files.txt`.

Requests to the storage are not part of CloudFront's plan. What visitors ask for is kept at the edge until the next
deploy, so there are few of them, and the budget alert is the last line.

## How a change goes live

1. A pull request runs `checks.sh`. `site.yml` gives a pull request no access to a cloud.
2. It is approved and merged. [site.yml](../.github/workflows/site.yml) builds it once.
3. It looks at both clouds, as an identity that can do nothing else. The looks say what
   would change, in the stacks and in the files. The look for Google signs in nowhere: it names the files and the settings, and
   says how what `gcp.oplf.dev` serves differs from them.
4. One by one, with no approval: the deploy to Azure, then the one to AWS, then the one to Google's preview channel, and the
   step that puts it on Google's live channel. Each runs in the environment `site`, whose identity on each cloud may deploy the
   site and little else ([bootstrap](../bootstrap/README.md#the-sites-identity)). A deploy stops unless it is the same run, the same
   plan, the same files and the same starting point that its look has shown. It also stops if the plan would delete or
   replace something, if there is a newer version on `main`, or if the last night run did not succeed.
   A deploy that would certainly change nothing on its cloud is skipped. [quiet.py](deploy/quiet.py) says
   when that is certain. A deploy that a person starts by hand is never skipped.
5. It then asks for every address as a visitor would, and fails unless the bytes are those that were built, the security
   headers are there, no cookie is set, there is nothing to sign in to, and an address that does not exist gets a 404.

GitHub's clock is set to start a build and the looks at 06:41 UTC, and no deploy. It may start them late or not at all. The
looks end red if what is live is not what `main` says, because somebody has changed it or a deploy has still to run.

With no approval, two merges close together need no person. An older run that has not begun to deploy is cancelled or skips
its deploys. One that is deploying ends that cloud and skips the later ones. A deploy job of it is red only if the newer push
arrives after it asked about one and before that step's own first question, or after its preview on Google, whose live step then
refuses. Its last job, `seen`, is red if a live copy shows a page badly, or does not serve the files of a deploy that succeeded
in that run while no newer push has a run. The
newer run waits to look at Azure and AWS until the older deploy of that cloud has ended, then deploys what is on `main`.

[deploy.py](deploy/deploy.py) does this, and its tests run against stand-ins for each cloud:
[test_deploy.py](deploy/test_deploy.py) and, for Google, [test_google.py](deploy/test_google.py).
The very first deploy has to wait until the night run has succeeded once on its schedule.

## Taking a bad site back

1. Revert the pull request that brought it, and merge the revert: it deploys like any change, after the same tests. A start by hand
   of an older commit does not deploy.
2. If OSV has named one of its packages since then, the build stops, in the pull request's checks too: in the same pull request
   a person records the finding in [looked-at.json](scripts/looked-at.json), with why and until when.
3. A cloud whose last night run failed takes no deploy, the revert's neither, because something of it may still run and cost:
   re-run all jobs of that scheduled night run until it is green, then those of the site's run. The other clouds are not held.

## Trying the site before and after a deploy

On a push to `main` and by hand, the build job runs the unit tests and the browser tests on the pages it has just built, before
it hands them on; red means no cloud gets them. After the deploys the job `seen` opens the start page, `/live/` and a page in
Spanish and French on each live copy ([look-live.mjs](scripts/look-live.mjs)), and compares the list of files that the copy
serves with its own build of the same commit, unless that run did not deploy there. It tries for about a minute, turns the run red
and holds nothing back, because nothing of one cloud goes to another. A change that only production may make (the look says so) is started by hand
with `as-production` ticked. Approve or reject such a run soon: while it waits, later deploys to that cloud may wait behind it.

## The copy on Azure answers as azure.oplf.dev too

Each deploy to Azure, after the upload and the check of what visitors get, has the static web app answer as `azure.oplf.dev`
(the name from [dns/names.json](../dns/names.json)), beside its `*.azurestaticapps.net` address, which keeps working. It adds
that custom domain once, with TXT validation (`dns-txt-token`), and from then on only says how it stands. It never waits for
Azure's operation of the name (that ends only once the TXT is in the zone), never adds it a second time, never deletes it,
and writes nothing outside Azure. The dns stack makes the records ([dns/README.md](../dns/README.md)), and its look allows a
copy's name in `DNS_COPIES` only once the copy answers for it, so the order is (each dns step approved by the owner):

1. A deploy to Azure adds the name and prints `For DNS_PROOFS: {"_dnsauth.azure": {"type": "TXT", "content": "…"}}`. Azure
   makes the TXT within about a minute; if it is later, the next deploy prints it. When nothing else is to be deployed, a
   person starts that one by hand, here and below.
2. The owner adds that to `DNS_PROOFS` and applies the dns stack: the TXT `_dnsauth.azure.oplf.dev`. Soon: Azure checks less
   and less often, and gives up after about two days (`Failed`) if the TXT is not there.
3. Azure sees the TXT and validates the name, usually within minutes, at times much later. Each deploy says how it stands;
   once it is `Ready` it prints `For DNS_COPIES: {"azure": "<the site's host>"}`.
4. The owner adds that to `DNS_COPIES` and applies the dns stack: the CNAME `azure.oplf.dev` → the site's host, not proxied.
   Azure's free certificate for the name follows, and it is renewed only while this CNAME stays. Microsoft's pages on Static Web Apps name no CA; its pages on App
   Service's and Container Apps' free certificates name DigiCert, which the zone's CAA allows. The first certificate will
   show it.
5. The dns stack's look is green once `https://azure.oplf.dev/files.txt` is the same as at the site's own address.

Google's live step prints its record for `DNS_COPIES` only once the certificate is active. Azure's comes at `Ready`, which
already means the name is proven by the TXT and held by this site, so nobody else can take it before the CNAME comes.

If Azure gives up on the name (`Failed`, for example when the TXT came too late), the deploy says so: a person deletes the
name in the portal (`cloud-labs-site` → Custom domains), and the next deploy adds it again, with a new TXT. The same is how it
is taken away for good, after it is out of `DNS_COPIES` and `DNS_PROOFS`. Custom domains and their certificates cost nothing
on the Free plan, which allows two. The receiver on Azure lets in `https://azure.oplf.dev`, the front door
`https://oplf.dev` and the azurestaticapps.net origin, and nothing else (`PLATFORM_LIVE_ORIGINS` in live/).

## The copy on Google: a preview first, then live

The same build also goes to Firebase Hosting, in a Google Cloud project of its own that has no billing, so it can cost
nothing. It goes first to a preview channel that ends after a day (`deploy-gcp`, `deploy.py apply gcp`). Then a job of
its own (`release-gcp`, `deploy.py apply gcp live`) asks that channel for every page, and only if it answers with exactly
this run's files, with the headers that protect visitors,
does the live channel take it, at the site's own address (`https://oplf-cloud-labs.web.app/` while that name is ours; the
receiver on Google lets in that origin alone). There is no Terraform stack for it: the deploy makes
the site through Firebase's own API.

- The live step also has the site answer as `gcp.oplf.dev` (the name from [dns/names.json](../dns/names.json)), beside its
  web.app address: it adds that custom domain to the site once, then only says how it stands (ownership, host, certificate)
  and prints the records that Firebase asks for in the zone, in the form of `DNS_PROOFS` and `DNS_COPIES`. The dns stack makes
  them ([dns/README.md](../dns/README.md)); the deploy writes nothing outside Firebase. A record of another form, or outside
  that name, stops it. Custom domains and their certificates cost nothing on a project without billing. The receiver on
  Google lets in `https://gcp.oplf.dev`, the front door `https://oplf.dev` and the web.app origin, and nothing else.
- The live step uploads nothing and makes nothing else. It takes the version that the preview channel shows, and only if that
  version carries this run's mark and holds exactly the files that were looked at. Firebase takes each file by the SHA-256
  of its packed (gzipped) bytes, and its list of a version's files may give that hash or the one of the bytes as built:
  either is taken, since both stand for exactly those bytes. When the files differ, the stop names how many are missing,
  more or of other bytes, and the first few paths, never a hash.
- Firebase adds two files of its own to every version: `/__/firebase/init.js` and `/__/firebase/init.json`, the script and
  the settings that would set up its JavaScript SDK ([reserved URLs](https://firebase.google.com/docs/hosting/reserved-urls)).
  They are not part of the site and no page loads them, so the live step sets aside exactly these two, says so, and takes
  nothing else under `/__/` or anywhere. They are served on every Firebase Hosting site; the settings are the project's
  public web settings, the project's id among them. A file of the site under `/__/` stops both steps: Firebase keeps those
  addresses for itself. A preview that has ended, or that shows
  another run's version, stops it before anything is released: then run all jobs again.
- The pages name the copy's address once a deploy on file has put it there (`places.json`); until then they say it is built
  and not live yet. Its receiver is in `receivers.json`, and `hosting.json` lets the pages reach that one alone.
- The look at Google signs in nowhere. It asks `gcp.oplf.dev` as a visitor does: every file that was built or that the live
  `files.txt` names, and the headers of `hosting.json` on each answer. The clock's look is red while either differs, so also
  between a merge and the end of `release-gcp`. A file that is live and on neither list is not seen.

- The deploy acts as `site-deploy`, which may only publish to Firebase Hosting in that project. GitHub's token is
  exchanged for Google's, which may only become `site-deploy`. The look needs no cloud, so it gets no token for one.
- The site's name is the first of `oplf-cloud-labs` and `oplf-svg-cloud-labs` that is free. The project's own default
  site, which is named after the project, is never used.
- [hosting.json](deploy/hosting.json) holds the headers. Firebase does not say which rule wins where two match a path, so
  its two rules never do: one for `/_astro/`, one for everything else.
- Errors show Google's code alone, such as `PERMISSION_DENIED` or `ALREADY_EXISTS`, never its message.
- After each release, the check of what visitors get runs against that channel's address: the preview's, then the live one.
- Unlike AWS and Azure, Google's copy does not refuse what is sent to it: Firebase Hosting answers a `POST`, `PUT`, `PATCH`
  or `DELETE` as it answers a `GET`, and has no setting to refuse one (only a rewrite to a function could, and that costs
  money). Nothing is stored. So the check asks for something else there: each of those methods, sent to `/` and to
  `/files.txt`, must get exactly the bytes that were built, with status 200 and no cookie.

## The first deploy to AWS

The distribution is created switched off, because without the plan a flood of requests would cost money. Pipelines may
not subscribe to anything, so a person does it once:

1. In an account made with **Sign up for AWS (new)**, AWS's own policy denies the plan's API. In the management account,
   open **AWS Organizations**, **Policies**, **Service control policies**, and add `pricingplanmanager:CreateSubscription`,
   `pricingplanmanager:GetSubscription` and `pricingplanmanager:ListSubscriptions` to the statement `UsEast1Partitional` of
   `AdvancedModeRegionRestrictionSecurityControlPolicy`. Add no others: without them nobody in the account can move the
   site to a plan that costs money. Until this is done, the look at AWS stops and says so.
2. Deploy, then open the distribution `cloud-labs site` in the CloudFront console and choose the **Free** plan. Keep the
   protections that it offers.
3. When the plan is active, start the workflow `site` on `main` by hand. The look says `enabled`, and after the deploy the
   site is public.

If AWS says that the account has to be verified first, or that it cannot have a plan, the site stays off there and costs
nothing. The same workflow switches it off again if it ever leaves the plan.

## aws.oplf.dev

The copy on AWS also answers as `aws.oplf.dev` (the name from [dns/names.json](../dns/names.json); a test keeps
[infra/aws/main.tf](infra/aws/main.tf) the same), beside its `*.cloudfront.net` address, which stays in any case:

1. A deploy makes a certificate of ACM for that one name in us-east-1, where CloudFront takes them, proven by DNS. ACM waits for
   one CNAME in the zone. After the files and their check, the deploy prints that record in the form of `DNS_PROOFS`; the dns
   stack makes it ([dns/README.md](../dns/README.md)). It stays there for good: ACM renews by itself only while it is there.
2. Once ACM says `ISSUED`, the next deploy adds the name to the distribution, with that certificate, by SNI only and with TLS 1.2
   at least. Until then nothing waits and nothing changes for visitors; between the two, the site's morning look says the
   deploy waits.
3. Then `DNS_COPIES` gets `aws`, and the dns stack makes the name itself, a CNAME to the distribution.

A certificate in any state but pending or issued makes the deploy red, after the pages and their check. If ACM ever stops
calling it issued, the name falls back to nothing here, and the dns stack's look of the name is red.

The front door `oplf.dev` reaches this copy through Cloudflare's proxy, which asks the distribution for `oplf.dev` itself: as
Host, in TLS (SNI), and in its check of the certificate (Full strict). Sending another name there needs Cloudflare's Enterprise
plan. So the distribution answers for the apex too, the one apex that the free plan allows:

1. A deploy makes a second certificate, for `oplf.dev` and `aws.oplf.dev`, proven the same way. ACM keeps one record for each
   name in an account, so the record of `aws.oplf.dev` is the one already in the zone; only the apex's is new. The deploy
   prints both in the form of `DNS_PROOFS`.
2. Once ACM says `ISSUED`, the next deploy moves the distribution to it, with both names. The first certificate then stays,
   unused: ACM no longer renews it, the deploy no longer looks at it, and a person may delete it.
3. Then the dns stack points the apex at the distribution, through the proxy (base's part).

A deploy never deletes or replaces, so the first certificate is never touched by it. The receiver on AWS lets in
`https://aws.oplf.dev`, the front door `https://oplf.dev` and the `*.cloudfront.net` origin, and nothing else (webhook-platform).

## oplf.dev, the front door

The domain itself is to be the front door: Cloudflare in front of a copy, then Cloudflare's load balancer between copies, and a
switch by hand as the last resort. The dns stack and each cloud make it; the site only names it and asks it:

- [packages/core/data/domain.json](packages/core/data/domain.json) holds the domain and each copy's name, as the dns stack
  makes them. The pages read it, not [dns/names.json](../dns/names.json): a page that read `dns/` would not start the site's
  workflow when it changes. A test (pages/test/front.test.ts) keeps the two the same, and ci runs it on every pull request.
- `front` there is `false` until a person sets it, by a reviewed change, once the domain itself answers. The test refuses it
  while `dns/names.json` describes no front door; that the stack describes one is not enough, since only the owner's variable
  and an approved dns run make the record. Once it is `true`, every page names `https://oplf.dev/…` as its own address (`rel=canonical`), and the deploy to AWS and
  Google's live step each end by asking `https://oplf.dev/files.txt` and `/` as a visitor: exactly the bytes that were built,
  no cookie, HSTS for a year, and which copy answered. Asked in both, a run whose AWS deploy could not run still asks it. It
  waits up to ten minutes for a cache to catch up, then is red. Before that, it says that it did not ask.
- Every copy says which it is, `x-copy: aws`, `azure` or `gcp`, a header of the site's own: behind the front door the clouds'
  own headers tell apart AWS alone. An answer without it is red. Google's live step also asks `gcp.oplf.dev` once Firebase
  serves it: this build's list of files, from the copy on Google.
- /how/ lists each copy's own name, with its list of files, and the ways that were compared to keep the front door up, with
  what each costs. The claims `no-dangling-names` and `front-door-survives` stay to come until their evidence is there.

## Taking it down

The pipelines never delete it. On Azure, first take `azure` out of `DNS_COPIES` and `DNS_PROOFS` and apply the dns stack,
so that no name points at a host that someone else could take; then delete the static web app `cloud-labs-site` in the
resource group `rg-cloud-labs`. On AWS, in this order, so that it is never on without the plan:

1. Disable the distribution.
2. Cancel the plan. In the kind of account above, add `pricingplanmanager:CancelSubscription` to the same statement first.
3. Delete the distribution, and the firewall (web ACL) that came with the plan, which costs money without it.
   Then the certificates of `aws.oplf.dev` and of `oplf.dev` in ACM, us-east-1 (CloudFront lets them go only once the
   distribution is gone).
4. Empty and delete the bucket that starts with `cloud-labs-site-`.

Take `site` out of `stacks.json` last, and delete its two states.
