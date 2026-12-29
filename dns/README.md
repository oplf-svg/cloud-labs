# The domain

The owner's domain, `oplf.dev`, is registered with Cloudflare's registrar, and its zone is on Cloudflare's DNS. This folder holds
what is in the zone and two looks at it. The domain stands in [names.json](names.json) and as the stack's default; a test keeps
the two the same. The copies are at `aws.`, `azure.` and `gcp.oplf.dev`; the front door is the apex, `oplf.dev`, proxied through
Cloudflare to one of them ([below](#the-front-door)). `www.oplf.dev` sends everyone to the apex ([below](#www)).

The stack is applied by the workflow dns ([.github/workflows/dns.yml](../.github/workflows/dns.yml)): after a push to `main`
that changes `dns/`, or a run started by hand, the apply waits for the owner's approval, and each day the look runs alone.
Agents do not change `.github/workflows`: a change of the workflow is drafted as [deploy/workflow.yml](deploy/workflow.yml),
which the owner copies there unchanged. The front door is made only while the repo variable `DNS_FRONT` names a copy.

## What the stack makes ([infra](infra))

| Part | What |
|---|---|
| DNSSEC | On. The registrar is Cloudflare's own, so it puts the DS record at the registry by itself |
| Always HTTPS, TLS 1.2 at least, SSL Full (strict) | Zone settings. They hold only for what Cloudflare itself serves, the proxied apex: from Cloudflare to a copy only over HTTPS, to a certificate valid for the apex. For each copy's own name it is its own cloud's settings that count (see the site's deploys) |
| Cloudflare's own certificate (Universal SSL) | On only while there is a front door, for the proxied apex and `www`; on the free plan it covers the apex and `*.oplf.dev`. While it is on, Cloudflare adds CAA records for its own CAs, wildcards too, that do not show in its API: names.json lists them (`caa_cloudflare`) |
| Proofs | The records that a cloud asks for to prove the name is the owner's, at first and at each renewal: ACM's CNAME under `aws.`, Azure's TXT at `_dnsauth.azure.`, the TXT of a certificate's challenge (the variable `proofs`). Never at a copy's own name |
| CAA | Only the CAs that the three clouds' own certificates come from may issue for the domain and every name under it, and none may issue a wildcard. While there is a front door, Cloudflare's own CAs may issue too, wildcards included: [names.json](names.json) |
| The front door | The apex, proxied: a CNAME to the copy on AWS once DNS_FRONT names a front; a cache rule, the free plan's one rate rule, Bot Fight Mode (off until the owner decides); and, once names.json takes it, Cloudflare's load balancer (below) |
| `www.` | With a front door only: a proxied AAAA record at `100::`, which leads nowhere, and one redirect rule ([below](#www)) |
| `aws.`, `azure.`, `gcp.` | A name for each copy of the site, made only once the copy answers for it (the variable `copies`), but for `gcp.`, whose record is Firebase's proof (below). Not proxied, so each cloud serves its own certificate |

| CAA | For | Source |
|---|---|---|
| `amazon.com`, `amazontrust.com`, `awstrust.com`, `amazonaws.com` | CloudFront's certificate from ACM | [AWS](https://docs.aws.amazon.com/acm/latest/userguide/setup-caa.html) |
| `digicert.com` | Static Web Apps' free certificate | Microsoft says it of App Service's free certificates ([Microsoft](https://learn.microsoft.com/azure/app-service/configure-ssl-certificate)); its page on Static Web Apps names no CA. The daily look and the first certificate will tell |
| `letsencrypt.org`, `pki.goog` | Firebase Hosting's certificate | [Firebase](https://firebase.google.com/docs/hosting/custom-domain) |
| `comodoca.com`, `digicert.com; cansignhttpexchanges=yes`, `letsencrypt.org`, `pki.goog; cansignhttpexchanges=yes`, `ssl.com`, each as issue and issuewild | Cloudflare's edge certificate for the apex, added by Cloudflare itself while Universal SSL is on, that is, while there is a front door | [Cloudflare](https://developers.cloudflare.com/ssl/edge-certificates/caa-records/) lists `sectigo.com` for the same company's `comodoca.com`, leaves out DigiCert, and says the list is not exhaustive and can change. These five are what the domain's own name servers answered on 28 December 2026 |

Cloudflare's own edge certificate is the only free one, and it always covers `*.oplf.dev` too, so the narrowest fix is to change
none of our records: our `issuewild ";"` stays, and Cloudflare's own records let its five CAs issue, for every name and
wildcards too, and no other CA beyond the clouds' own. That is wider than before, so the stack turns Universal SSL on only while
there is a front door: without one, ours are all there is. The daily look is red on any CAA record more or fewer than it
expects, so a change of Cloudflare's list is seen, and a reviewed change of names.json answers it. For a CA that is on both
lists, DigiCert and Google's, only Cloudflare's form of the issue record is served; it allows that CA as ours does. A paid certificate (Advanced
Certificate Manager) would let us choose one CA and leave out the wildcard. The first time DNS_FRONT is set, Cloudflare issues
its certificate only after Universal SSL comes on. Its docs give a new zone 15 minutes to 24 hours, and no time for turning it on
again: until it is there the apex answers with a certificate error, and the looks are red.

Which copy answers how:

| Cloud | Record | Points at | The copy must also |
|---|---|---|---|
| AWS | CNAME | the distribution's `*.cloudfront.net` | carry the name as an alternate domain, with an ACM certificate in us-east-1 |
| Azure | CNAME | the static web app's `*.azurestaticapps.net` | have the name added as a custom domain |
| Google | CNAME | the site's own `oplf-cloud-labs.web.app` (names.json's `home`), and nothing else | have the name added to the Firebase site; this CNAME is also what proves the name to Firebase |

### A name that is its own proof

Firebase gives `gcp.` a certificate only once the CNAME at the site's web.app host is in the zone: until then the name does not
answer as ours, and no-dangling-names would be red. So it allows one exception, and says it on every run:

- only for a copy with a `home` in names.json (Google's), and only while its record points exactly there: the stack refuses any
  other target for it, and the looks never count another as proving;
- only for `proving_hours` (48) after Cloudflare made the record (its `created_on`), and never after `proving_ends` (21 December
  2026), which only a reviewed change moves: making the record again starts no window past that. A record that does not say
  when it was made, or says a time to come, is never proving;
- only while the name answers nothing or an error: a name that serves another `/files.txt` or redirects is red at once, as is a
  target that either resolver does not find, a home that does not answer, or a proxied name;
- the look prints `proving, … red from <time> UTC` and ends with `holds, while gcp. CNAME still proves`; the daily look prints
  the same for HSTS. From that time on it is red like any other name, until Firebase serves it.

What this does not catch: were the Firebase site ever deleted and its name `oplf-cloud-labs` taken by someone else, their site
would serve their own `/files.txt` both at the home and at `gcp.`, and the look would compare the two and be green. That was so
for every CNAME already; Firebase makes it cheaper, since the CNAME itself proves the name. The site's own look, which compares
the copy with the build of `main`, is what would see it.

AWS and Azure need no exception: ACM and Azure prove the name by records of their own (`proofs`), so their CNAME comes last.

## The front door

`oplf.dev` itself, proxied through Cloudflare to the copy on AWS, on Azure or on Google, as the owner decided on 7 December.

| Step | What | Who | Cost |
|---|---|---|---|
| 1, the free proxy | The apex, a proxied CNAME to the copy on AWS; Universal SSL on; SSL Full (strict); a cache rule; one rate rule | This stack, once DNS_FRONT names a front, on the owner's approval | Free |
| 2, the load balancer | A monitor of `/files.txt`, a pool per cloud (three), and a balancer at the apex that sends visitors to the front copy first and, while it fails its monitor, to the next (failover: steering off, pools in order) | The owner subscribes in the dashboard; then a reviewed change sets `front.balancer` in names.json | 10 USD a month for our three, before tax ([below](#the-load-balancer)) |
| 3, the manual flip | DNS_FRONT, `aws`, `azure` or `gcp`, by hand only. Without the balancer, `azure` and `gcp` route the apex to that copy's Worker; with it, it orders the pools | The owner changes the variable and approves one dns run; while AWS is down, the break-glass flip ([below](#while-aws-is-down)) | Free, up to 100,000 requests a day on a Worker |

### How each copy is reached

On the free plan Cloudflare sends the visitor's `Host: oplf.dev`, and the same name as SNI, on to the copy: overriding the Host
header, the SNI or the resolved name in an Origin Rule is for Enterprise plans only
([Cloudflare](https://developers.cloudflare.com/rules/origin-rules/)).

- **AWS takes the apex itself**: CloudFront carries `oplf.dev` as an alternate domain, with an ACM certificate for it (the AWS
  part's change; its proof goes in DNS_PROOFS as `_<hex>`). The apex's record always points at the distribution, and Cloudflare
  checks CloudFront's certificate for `oplf.dev` (Full, strict). names.json's `front.apex` lists the copies that do this.
- **Azure and Google cannot**: Azure's static web app serves only a name it knows, by both SNI and Host, and renews a custom
  domain's certificate only while the name resolves to it, which the apex behind Cloudflare never does; Firebase proves a name
  by a record at that very name, which at the apex is already the front door's. So each is asked at its own name,
  `azure.oplf.dev` and `gcp.oplf.dev` (`front.own_name`), with its own certificate for that name:
  - without the balancer, by its Worker ([infra/worker.js](infra/worker.js)), `front-door-azure` or `front-door-gcp`. Both
    stand while there is a front door, and only the front's has the apex's route, so a flip moves only the route. The Worker
    takes every request to `oplf.dev` and asks its copy for the same path and query. GET and HEAD only; none of the visitor's
    cookies or credentials are sent on, no cookie is added, nothing is logged, and a redirect is passed on, not followed (one to
    the copy's own name is kept on the apex). It is turned off at the account's `workers.dev` name. On the free plan the
    account's Workers may run 100,000 times a day: past that, until midnight UTC, the route either answers Cloudflare's error
    1027 or skips the Worker, so that the apex goes to AWS, as the route's mode in the dashboard says
    ([Cloudflare](https://developers.cloudflare.com/workers/platform/limits/)); the provider cannot set it, and no-dangling-names
    is red either way. A storm of crawlers while Azure or Google is the front can do that, and adds nothing to the bill;
  - with the balancer, as the endpoint's address and Host. The Workers stand then too, with no route, for a move by hand.
- **Which name the balancer uses towards a copy**: Cloudflare's docs, searched on 28 December 2026, do not say which SNI a
  visitor's request gets at an endpoint whose Host we set. So it was tried that day on a spare name, one copy at a time: 12 of
  12 requests answered 200 with the right copy and the same bytes, for each of the three
  ([below](#the-one-off-test-before-switching-on)).

### www

`https://www.oplf.dev/any/path?any=query` answers with a permanent redirect (301) to `https://oplf.dev/any/path?any=query`,
whichever copy is the front. Cloudflare answers it itself and asks no copy: a redirect rule of the free plan, one of 10
([Cloudflare](https://developers.cloudflare.com/rules/url-forwarding/)). The record only brings the request there: proxied, at
`100::`, an address kept for discarding, so nobody can claim it. Cloudflare's own certificate covers it (the apex and
`*.oplf.dev`, [Cloudflare](https://developers.cloudflare.com/ssl/edge-certificates/universal-ssl/limitations/)). A plain
`http://www.` ends at the same place. Free. It stands only while DNS_FRONT names a front. It needs one new right on each token,
Single Redirect ([below](#the-token)).

### The rules

The cache and the rate rule hold for the apex only. The copies stay reachable at their own names and their clouds' hosts, under their clouds' rules.

- **Cache**: Cloudflare keeps nothing at the apex but the build's hashed files under `/_astro/` (`front.kept`), whose names
  change with their content. On the free plan it keeps an answer 2 hours at least
  ([Cloudflare](https://developers.cloudflare.com/cache/how-to/edge-browser-cache-ttl/)), and CloudFront asks shared caches to
  keep a page a year, so a page or `/files.txt` kept there would hide a deploy: the looks would then compare a copy's
  `/files.txt` with itself and stay green. So pages show a deploy at once, with no purge. Browsers keep to the copy's own
  `Cache-Control`; a second rule says so for the hashed files, since Cloudflare would else make it four hours for a file that a
  copy does not have yet. What a Worker answers is not kept, but its own requests to a copy's name fall under Cloudflare's default
  caching, which keeps `.js` and `.css` by their headers; `/files.txt` and pages are not among them.
- **Rate**: the free plan's one rule, by address in each data centre: more than `front.rate.requests` requests in 10 seconds
  are blocked for 10 seconds. The free plan allows nothing longer.
- **Bot Fight Mode**: off (`front.bot_fight_mode`), as the lead decided for the owner on 7 December. It sets the cookie
  `__cf_bm` on visitors ([Cloudflare](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/cloudflare-cookies/)),
  where the site says it sets none, and no rule can spare our own looks from its challenges
  ([Cloudflare](https://developers.cloudflare.com/bots/get-started/bot-fight-mode/)). The stack holds it off, so turning it on
  in the dashboard shows as drift. The block of AI crawlers is not set here either: it waits for the owner's word.

### The looks

- no-dangling-names, with DNS_FRONT: the apex is exactly a proxied CNAME to the AWS copy's own host; `https://oplf.dev/files.txt`
  is what the front copy serves at its cloud's own address; and its copy header (`front.copy_header`, which every copy sends
  with its own name) names the front copy, with the balancer too: another copy answering means the front is passed over. An answer
  without the header, or from Cloudflare's cache, is red. www is exactly the stack's proxied record and answers a path with a query
  with 301 to the same on the apex. The zone's Worker routes are exactly the stack's: the apex to
  the front's Worker while Azure or Google is the front without the balancer, none otherwise. With the balancer, the zone has exactly one, at the apex: on, proxied, its pools on and in
  DNS_FRONT's order, the fallback AWS's; a balancer that is gone or off would otherwise leave AWS answering and nothing said.
  Without DNS_FRONT, any record at the apex is red.
- The daily look: the apex answers its page with 200 through Cloudflare, with HSTS for a year; `www` redirects as above; with the
  balancer, each pool is
  healthy in every region its monitor checks from. CAA: ours, and Cloudflare's own only while there is a front door.

### The manual flip, as a drill

The drill times a flip from the moment the owner decides. Start [look/drill.py](look/drill.py) first. It asks for
`https://oplf.dev/files.txt` every 5 seconds, as any visitor does, prints each change it sees with the time since it started,
and stops once three answers in a row say (the copy header, not from Cloudflare's cache) they come from the copy it waits for and
serve that copy's `/files.txt`. It needs no sign-in.

1. `python3 dns/look/drill.py azure` in a terminal on the Mac (or `aws` to flip back). The clock starts.
2. In the repo's settings (Secrets and variables, Actions, Variables), set `DNS_FRONT` to `azure`.
3. Actions, the workflow dns, Run workflow on `main`. Its look shows, without the balancer, `create cloudflare_workers_route.front[0]`
   (from `aws`), `update` or `replace` of it (between `azure` and `gcp`) or `delete` of it (back to `aws`); with it,
   `update cloudflare_load_balancer.front[0]`.
4. Approve the job deploy in the environment `dns`.
5. The drill prints the time when the apex answers from the other copy. Write it down with the date.

Nothing flips by itself: the variable, the run and the approval are a person's, and the balancer's own failover needs nobody.

Before relying on Azure or Google by their Workers, test each once on a spare name:

1. A proxied record `flip-test.oplf.dev` (a CNAME to the AWS copy) and a route `flip-test.oplf.dev/*` to `front-door-azure`
   (then `front-door-gcp`).
2. `curl -sSD - https://flip-test.oplf.dev/files.txt` answers 200, the copy header says `azure` (`gcp`), and the bytes are
   those of `https://azure.oplf.dev/files.txt` (`gcp.`).
3. Delete the record and the route by hand: no-dangling-names is red while they stand, as it should be.

### While AWS is down

The dns stack's state is in the AWS bucket, and its jobs sign in to AWS, so with AWS down no dns run can flip. The break-glass
flip needs only Cloudflare, and the Workers already stand:

1. In Cloudflare's dashboard (oplf.dev, Workers Routes), add the route `oplf.dev/*` to `front-door-azure` (or `front-door-gcp`).
   The apex answers from that copy within moments; `python3 dns/look/drill.py azure` times it.
2. Set `DNS_FRONT` to the same copy, so that main says what the zone is.
3. Once AWS is back, the stack takes the route over. A route made by hand is not in its state, and a deploy never imports, so:
   run the workflow dns (its look shows `create cloudflare_workers_route.front[0]`); just before approving, delete the hand-made
   route in the dashboard; then approve at once. For the seconds between the two the apex goes to AWS, which is back by then.

Until step 3 the morning's looks, which run even when AWS and the state cannot be reached, are red: until step 2 the apex is
not answered by DNS_FRONT's copy, and until step 3 the morning's plan wants to make the route. That is the drift being said, not
a fault. A plan that hangs past the look job's 20 minutes ends the job before the looks run; it is red then too.

With the balancer, a copy that is down is passed over without anybody. If the balancer itself is wrong (a pool that counts as
healthy while visitors fail), or gone, only Cloudflare's dashboard is needed:

- turn off the pool of the bad copy (`front-aws`, ...): visitors go to the next one; or
- add the route `oplf.dev/*` to `front-door-azure` (or `front-door-gcp`): a Worker's route takes the request before the
  balancer. That is how Workers work, and the drill below is where to see it here.

Afterwards turn the pool on again, or delete the route: the stack never adopts a hand-made route while the balancer is on, and
a dns run turns a pool back on. The looks are red until then.

### The choices, for security and cost

| Choice | Why | Cost |
|---|---|---|
| Keep only the hashed files at the apex; pages and `/files.txt` never; no purge | A deploy shows at once, and no token or workflow can empty the cache. The crawler protection is the rate rule, and the copies' own CDNs | Free |
| One rate rule, 100 requests in 10 s per address | Crawlers and floods that would cost the copies; it is the free plan's only one | Free |
| Bot Fight Mode off (the owner and the lead, 7 December) | It sets `__cf_bm` where the site promises no cookie, and its challenges cannot spare our looks. The cache and the rate rule are the crawler protection | Free |
| SSL Full (strict); our CAA unchanged | Cloudflare checks each copy's certificate | Free |
| Universal SSL only while there is a front door | Its CAA records let five CAs issue, wildcards too; two of them, `comodoca.com` and `ssl.com`, are not among ours | Free |
| Azure and Google at their own names, by a Worker or the balancer | Neither can keep a certificate for the apex behind Cloudflare | Workers free, up to 100,000 requests a day, then error 1027 or AWS until midnight UTC; balancer 10 USD a month |

### What else hangs on one cloud

| Gap | Fix | Cost | What the owner does |
|---|---|---|---|
| Google was no front | `gcp` in `front.clouds`: its Worker and, with the balancer, its pool, both at `gcp.oplf.dev` | Worker free; a third endpoint of the balancer: below | As for Azure |
| A flip ran only through AWS (state and sign-in) | The break-glass flip in the dashboard ([above](#while-aws-is-down)): the Workers stand, so it is one route; the next dns run settles it | Free | Keep the runbook |
| The morning's looks waited for AWS | They now run even when the sign-in to AWS or the plan fails (but not past the job's 20 minutes), and the run is red for the plan | Free | Nothing |
| Cloudflare itself: DNS, proxy, Workers, balancer | Accepted limit. A second DNS provider needs outgoing zone transfers, which Cloudflare gives Enterprise customers only ([Cloudflare](https://developers.cloudflare.com/dns/zone-setups/zone-transfers/cloudflare-as-primary/)), and Cloudflare's registrar keeps the domain on Cloudflare's nameservers ([Cloudflare](https://developers.cloudflare.com/registrar/faq/)) | Enterprise, or a move to another registrar | Accept it, or decide on a move later |
| The dns stack's state in the AWS bucket | Kept there: state elsewhere would need a second identity and store to guard, for runs that the break-glass flip makes unneeded while AWS is down | Free | Nothing |
| The apex's record points at AWS | Only a copy that answers for the apex can be its target, and only AWS does; a Worker's route or the balancer takes every request before it | Free | Nothing |

## The load balancer

Taken: `front.balancer` in [names.json](names.json) is true. The steps below say how it was switched on and how to go back.

### The price (read in the dashboard when subscribing, 28 December 2026)

| What | USD a month, before tax |
|---|---|
| Base: 2 endpoints, one region, a monitor every 60 seconds | 5.00 |
| The third endpoint | 5.00 |
| Steering | off: 0 |
| DNS queries | the first 500,000 included, then 0.50 for each further 500,000 |
| **Total** | **10.00** |

Cloudflare bills DNS queries to balanced names
([billing](https://developers.cloudflare.com/billing/understand/how-charges-accrue/)). No page says that proxied requests are
billed. Queries add:

| Queries in a month | Extra | Total |
|---|---|---|
| Up to 500,000 (a proxied name's answer is kept for 5 minutes; one resolver that asks all month for three record types asks about 26,000 times) | 0 | 10.00 |
| 10 million (if every visitor's request counted as one, which no page says) | 19 x 0.50 = 9.50 | 19.50 |
| 259 million (100 a second all month, as an attack on the DNS might) | 518 x 0.50 = 259.00 | 269.00 |

The rate rule does not cover DNS queries, and no page offers a cap. A usage notification mails the owner at 400,000 DNS queries
([billing](https://developers.cloudflare.com/billing/understand/usage-based-billing/)); it warns and stops nothing. Two endpoints,
without Google, would be 5 USD.

### What it does, and what it does not

- **A copy goes down**: the monitor asks each copy for `/files.txt` every 60 seconds, from Western Europe, with a 5-second limit
  and 2 more tries. By that, a dead copy is passed over within about 75 seconds plus Cloudflare's own spreading of the news.
  Calculated, not measured. Meanwhile a request that cannot reach the copy (521, 522, 523, 525 or 526) is tried once at the
  next pool ([Cloudflare](https://developers.cloudflare.com/load-balancing/understand-basics/adaptive-routing/)); an error that
  the copy itself answers, such as 503, is not.
- **Every pool counts as down**: all requests go to the fallback, AWS, whatever its health.
- **A pool can be healthy while visitors fail**: the monitor reads one file from one region. It does not see a broken page, a
  fault elsewhere in the world, or a wrong SNI on visitors' requests. The retry at the next pool can then hide it from
  visitors; no-dangling-names is red when a copy other than the front answers it.
- **Redirects from Azure**: Azure answers a directory without its slash (`/es`) with its own full name,
  `https://azure.oplf.dev/es/` (seen on 28 December 2026). The Worker keeps that on the apex; the balancer does not, so such a
  visitor, when Azure answers, lands on `azure.oplf.dev`.
- **The subscription lapses**: a disabled balancer's name is answered by its DNS records
  ([Cloudflare](https://developers.cloudflare.com/load-balancing/load-balancers/dns-records/)), so visitors get AWS and nothing
  fails over. What happens to a balancer that is not paid for is not written; no-dangling-names is red if it is gone or off.
- **Google's copy goes** (it may after 14 February 2027): first a reviewed change takes `gcp` out of `front.clouds`, applied; then
  `gcp` out of DNS_COPIES, then the site is switched off. Its pool and Worker go with that. The price
  falls to 5 USD once the subscription has two endpoints. In the other order the stack refuses the plan, or the daily look is
  red.

### The one-off test, before switching on

It answers which SNI the balancer sends. It needs the subscription, and no change in the repo.

1. In the dashboard: a monitor as in [front.tf](infra/front.tf) (HTTPS, GET `/files.txt`, expect 200 and `index.html`, Host
   `oplf.dev`), a pool `test-azure` checked from Western Europe with the one endpoint `azure.oplf.dev`, its Host header
   `azure.oplf.dev`, and a proxied balancer `flip-test.oplf.dev` with that pool only, also as the fallback. The form starts with
   the apex as the name: type the spare name first.
2. `curl -sSD - https://flip-test.oplf.dev/files.txt` must answer 200 with `x-copy: azure` and the bytes of
   `https://azure.oplf.dev/files.txt`. A 525 or 526 means the SNI is wrong: **do not switch on**.
3. The same with `gcp` in place of `azure`.
4. AWS, the one copy whose address (CloudFront's own name) is not its Host: a pool `test-aws` with that address and the Host header
   `oplf.dev`, since CloudFront carries no spare name, and failover across pools on, as in front.tf. Then take the Host header
   away, as in front.tf: the pool must stay healthy on the monitor's Host alone (the spare name then answers 525, rightly).
5. Delete the test balancer, pools and monitor, all of them, before the change that switches on: they count against the
   subscription's endpoints. No look sees a test balancer while the balancer is off, so look in the dashboard.

Done on 28 December 2026: 12 of 12 for Azure, Google and AWS, every pool healthy, AWS's without its Host header too, and
everything deleted after it. Without that header the spare name answered 525: CloudFront has no certificate for it, so the SNI is the
visitor's own name, and for the apex CloudFront has one.

### Switching on: the owner's steps, in order

1. In the dashboard, open Load Balancing and read the price for 3 endpoints, a 60-second monitor, one region, no geo steering.
   **Over about 10 USD a month: stop here.**
2. Subscribe, and set the usage notification for DNS queries.
3. Add to the token that changes: Load Balancers Edit (the zone) and Load Balancing: Monitors and Pools Edit (the account).
   Add to the token that looks: the same two as Read. Before the merge.
4. Do the one-off test, and delete what it made.
5. Set `DNS_FRONT` to `aws`. Merge the change "dns: the owner took the balancer" and approve the dns run. Its look shows the
   monitor, three pools and the balancer to be created.
6. Run the workflow dns once more: its look must say "nothing to change". Then see the next morning's run (only that one runs
   the looks of the zone): both green.
7. Do the drill below.

### How to go back

1. A reviewed change sets `front.balancer` back to false; approve its dns run. The balancer, pools and monitor go; the apex is
   answered by its record again (AWS), or by the front's Worker.
2. Only then cancel the subscription in the dashboard. Cancelled first, the dns run may not be able to remove them.

In a hurry, turning the balancer off in the dashboard does the same for visitors (the record answers), and the looks are red
until the change is made.

### Failover drill

1. `python3 dns/look/drill.py azure` in a terminal.
2. In the dashboard turn off the pool `front-aws`. The drill prints when Azure answers. Write it down.
3. `curl -sSI https://oplf.dev/es/` answers 200.
4. Turn the pool on again; `python3 dns/look/drill.py aws` times the way back.
5. Once, the Worker's route over the balancer: add `oplf.dev/*` to `front-door-gcp`, run `python3 dns/look/drill.py gcp`, then
   delete the route.

This shows that traffic moves. It does not show how long the monitor takes to notice a dead copy, since turning a pool off
skips the monitor.

Done on 28 December 2026 on the live apex, asked every 2 seconds from one place. Every answer was 200.

| Change in the dashboard | The apex answers from | After |
|---|---|---|
| Pool `front-aws` off | Azure | about 4 seconds |
| Pool `front-aws` on again | AWS | about 3 seconds |
| Route `oplf.dev/*` to `front-door-gcp` | Google | first after about 8 seconds, every time from about 14 seconds on |
| Route deleted | AWS | about 2 seconds |

Until the route had settled, some answers still came from AWS. The files are the same in every copy, so a visitor does not see
it.

### What failover by DNS costs elsewhere

For two copies, one health check each over HTTPS that reads the page, and few queries. The list prices were read on 7 December
2026.

| | Cloudflare load balancer | Route 53 failover | Azure Traffic Manager | Cloud DNS routing policy |
|---|---|---|---|---|
| Zone | in the free plan | 0.50 USD a month | Azure DNS 0.50 USD a month | about 0.20 USD a month (0.000273973 USD an hour) |
| Health checks | in the subscription | 0.75 USD a month each outside AWS, plus 2.00 USD each for HTTPS and for string matching | 0.54 USD a month each outside Azure, plus 2.00 USD for HTTPS | about 4.00 USD a month each for HTTPS and content (0.005479452 USD an hour) |
| Queries | in the subscription | 0.40 USD a million | 0.54 USD a million | 0.70 USD a million (routing policy) |
| Two copies, a month | from 5 USD | about 10 USD | about 5 USD, besides the zone | about 8 USD; targets are addresses, not a CDN's host |
| Proxy, certificate, rules | Cloudflare's, as in step 1 | none: DNS only | none: DNS only | none: DNS only |
| Can it be used here | yes | no: the domain is on Cloudflare's registrar, which requires Cloudflare's DNS | no, for the same reason | no, for the same reason |

Sources: [Route 53](https://aws.amazon.com/route53/pricing/), Azure's retail prices API for Traffic Manager and Azure DNS,
[Cloud DNS](https://cloud.google.com/dns/pricing), [Cloudflare's plans](https://www.cloudflare.com/plans/), and
[Cloudflare's registrar](https://developers.cloudflare.com/registrar/faq/). Cloudflare's price is
the dashboard's, for two endpoints and one region; we take three ([the price](#the-load-balancer)).

## State

In the AWS state bucket, under `cloud-labs-dns/`, which is a prefix of its own:

- The bucket's policy already keeps every role of cloud-labs, the night's included, to `cloud-labs/` and `cloud-labs-live/`, so
  no night and no deploy of another stack can reach it.
- It needs no new place to keep, pay for or guard: versioning, encryption, the lock file and the bucket's policy are there.
- The state holds no secret: the zone's settings and records, which anyone can ask the DNS for, the DS record, which is public,
  and what Cloudflare says of the zone, which includes the ids of the zone and of the owner's Cloudflare account.
- Not on Cloudflare (R2): that would need a token with rights on the account, not on one zone, beside the one that changes
  the zone. And the state should not sit with the thing it describes, behind the same token.

The bootstrap has the role `gha-cloud-labs-dns` for it (bootstrap/aws/dns.tf): only a job of this repo in the environment `dns`,
on `main`, can use it, and it may read and write `cloud-labs-dns/*` and nothing else of AWS.

## Claim `no-dangling-names` ([look/names.py](look/names.py))

A name that points at a distribution, a static web app or an address that is gone can be taken over by whoever makes one under
the same host next: they then serve their page under the owner's domain, and nothing says so. The look reads every record in
the zone and is red if a record is there that the stack does not make (a cloud's proof counts once the stack makes it), if a record of the stack is missing or differs, if a copy's
name is proxied, if a CNAME's target is not found by two resolvers of two companies, or if a name does not serve the same
`/files.txt` as its copy does at its cloud's own address, but for a name that is its own proof, within its window (above). That last one says the name reaches our copy; whether that copy is
the build of `main` is the site's own look. A look that could not read the zone is red as well.
[test_looks.py](look/test_looks.py) holds the cases that must be red, such as a CNAME whose distribution is gone.

## The daily look ([look/daily.py](look/daily.py))

As any visitor sees it, with the token only to read when a record was made and, with the balancer, the pools' health: DNSSEC (a
DS record at the registry, and validated answers), CAA (exactly the records of the stack, and Cloudflare's own while there is a
front door, whose form replaces ours for a CA on both lists), HSTS (every copy's name asks browsers to keep to HTTPS for at least a year), and the front door
([above](#the-looks)). Each name is asked of the same two resolvers. With no copy named yet it is red, because it checked no
name.

## The token

Cloudflare's token for the stack may only do this. For this one zone: Zone Read, DNS Edit (records and DNSSEC), Zone Settings
Edit (always HTTPS, TLS, SSL), SSL and Certificates Edit (Universal SSL), Cache Rules Edit, Zone WAF Edit (the rate rule), Single
Redirect Edit (the redirect of www), Bot
Management Edit (to hold Bot Fight Mode off), Workers Routes Edit (the Worker's route) and, once the balancer is taken, Load
Balancers Edit. For the zone's account: Workers Scripts Edit (the Workers), and, once the balancer is taken, Load Balancing:
Monitors and Pools Edit. Workers Scripts Edit reaches every Worker of the account, not only these: there are no others today,
and the token stays in the environment `dns`, behind the owner's approval of every job. The looks take another, which may only read: the same with Read in place of Edit (the plan reads what
the stack sets, no-dangling-names the Worker's routes and, once the balancer is
taken, the balancers and pools, and the daily look the pools' health). These are the names of the
dashboard's token form ([Cloudflare](https://developers.cloudflare.com/fundamentals/api/reference/permissions/)); the API calls
the same ones Write. Both tokens need the new rights before this change is merged: the look of the push that merges it plans the
new rules, and is red without them. The stack's is a secret of the
environment `dns`, the looks' of the environment `plan`; neither is ever a variable of Terraform, so it is in no plan and no state.

## What the owner adds

- The environment `dns`: approval by the owner for every job, `main` only; the token that changes the zone as `CLOUDFLARE_API_TOKEN`.
- In bootstrap/aws: the role `gha-cloud-labs-dns` (only a job of this repo in `dns`, on `main`), with rights to read and write
  `cloud-labs-dns/*` and nothing else; reading `cloud-labs-dns/*` for cloud-labs' plan role; and `bootstrap/dns.json` with its
  subject, without which [deploy.py](deploy/deploy.py) does not apply. Until then the workflow is not registered with the tests
  of the workflows (bootstrap/scripts/test_workflows.py), which need that subject.
- The secret `CLOUDFLARE_LOOK_TOKEN` in the environment `plan`, and the variables `DNS_COPIES`, `DNS_PROOFS` and `DNS_FRONT`
  in the repo (`DNS_HOMES` only for a copy that is an address, and none is).
- Before the first DNS_FRONT: every copy sends `x-copy` (cloud-labs PR 118, merged and deployed), AWS serves `oplf.dev`
  (PR 117, its proof in DNS_PROOFS), and both tokens have the rights in "The token". Until then the looks are red once the
  apex is proxied, as they should be.
- Both jobs of the workflow pass `DNS_FRONT`. While the variable is not set, the stack makes no front door.
- [deploy/workflow.yml](deploy/workflow.yml) as `.github/workflows/dns.yml`: on a push to `main` that changes `dns/`, a look
  (as cloud-labs' plan role, with the token that reads) and, after approval in `dns`, the apply of exactly what the look showed;
  each morning the look alone, red if the zone is not what `main` says or if either look of the zone is red.

```bash
./checks.sh   # everything that can be tested without Cloudflare
```
