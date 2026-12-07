# The domain

The owner's domain, `oplf.dev`, is registered with Cloudflare's registrar, and its zone is on Cloudflare's DNS. This folder holds
what is in the zone and two looks at it. The domain stands in [names.json](names.json) and as the stack's default; a test keeps
the two the same. The front door will be at the apex, decided later; the copies are at `aws.`, `azure.` and `gcp.oplf.dev`.

Nothing here is applied yet, and no workflow runs it: agents do not change `.github/workflows`. The workflow is drafted as
[deploy/workflow.yml](deploy/workflow.yml), which the owner copies to `.github/workflows/dns.yml` unchanged, once the bootstrap
has the identity for it (see the end of this page).

## What the stack makes ([infra](infra))

| Part | What |
|---|---|
| DNSSEC | On. The registrar is Cloudflare's own, so it puts the DS record at the registry by itself |
| Always HTTPS, TLS 1.2 at least | Zone settings. They hold only for what Cloudflare itself serves, that is, a proxied record. No record is proxied today, so for each copy it is its own cloud's settings that count (see the site's deploys) |
| Cloudflare's own certificate (Universal SSL) | Off. While it is on, Cloudflare adds CAA records for its own CAs, wildcards too, to any zone with CAA records, and they do not show in its API |
| Proofs | The records that a cloud asks for to prove the name is the owner's, at first and at each renewal: ACM's CNAME under `aws.`, Azure's TXT at `_dnsauth.azure.`, the TXT of a certificate's challenge (the variable `proofs`). Never at a copy's own name |
| CAA | Only the CAs that the three clouds' own certificates come from may issue for the domain and every name under it, and none may issue a wildcard: [names.json](names.json) |
| `aws.`, `azure.`, `gcp.` | A name for each copy of the site, made only once the copy answers for it (the variable `copies`), but for `gcp.`, whose record is Firebase's proof (below). Not proxied, so each cloud serves its own certificate |

| CAA | For | Source |
|---|---|---|
| `amazon.com`, `amazontrust.com`, `awstrust.com`, `amazonaws.com` | CloudFront's certificate from ACM | [AWS](https://docs.aws.amazon.com/acm/latest/userguide/setup-caa.html) |
| `digicert.com` | Static Web Apps' free certificate | Microsoft says it of App Service's free certificates ([Microsoft](https://learn.microsoft.com/azure/app-service/configure-ssl-certificate)); its page on Static Web Apps names no CA. The daily look and the first certificate will tell |
| `letsencrypt.org`, `pki.goog` | Firebase Hosting's certificate | [Firebase](https://firebase.google.com/docs/hosting/custom-domain) |

A front door through Cloudflare would need Universal SSL on again, and Cloudflare's CAs in names.json: until both, the daily look
is red.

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

As any visitor sees it, with the token only to read when a record was made: DNSSEC (a DS record at the registry, and validated answers), CAA (exactly the records of
the stack), and HSTS (every copy's name asks browsers to keep to HTTPS for at least a year). Each is asked of the same two
resolvers. With no copy named yet it is red, because it checked no name.

## The token

Cloudflare's token for the stack may only do this, for this one zone: Zone Read, DNS Write (records and DNSSEC), Zone Settings
Write (always HTTPS, TLS), and SSL and Certificates Write (Universal SSL off). The looks take another, which may only read: Zone
Read, DNS Read, Zone Settings Read, and SSL and Certificates Read (the plan reads what the stack sets). The stack's is a secret of the
environment `dns`, the looks' of the environment `plan`; neither is ever a variable of Terraform, so it is in no plan and no state.

## What the owner adds

- The environment `dns`: approval by the owner for every job, `main` only; the token that changes the zone as `CLOUDFLARE_API_TOKEN`.
- In bootstrap/aws: the role `gha-cloud-labs-dns` (only a job of this repo in `dns`, on `main`), with rights to read and write
  `cloud-labs-dns/*` and nothing else; reading `cloud-labs-dns/*` for cloud-labs' plan role; and `bootstrap/dns.json` with its
  subject, without which [deploy.py](deploy/deploy.py) does not apply. Until then the workflow is not registered with the tests
  of the workflows (bootstrap/scripts/test_workflows.py), which need that subject.
- The secret `CLOUDFLARE_LOOK_TOKEN` in the environment `plan`, and the variables `DNS_COPIES` and `DNS_PROOFS` in the repo
  (`DNS_HOMES` only for a copy that is an address, and none is).
- [deploy/workflow.yml](deploy/workflow.yml) as `.github/workflows/dns.yml`: on a push to `main` that changes `dns/`, a look
  (as cloud-labs' plan role, with the token that reads) and, after approval in `dns`, the apply of exactly what the look showed;
  each morning the look alone, red if the zone is not what `main` says or if either look of the zone is red.

## If the front door goes through Cloudflare

The owner is weighing it: proxied names, Bot Fight Mode, a block of AI crawlers, a rate rule, and each copy reachable only through
Cloudflare. Nothing of that is built. It would change, together: `proxied` of the names, from fixed to a setting; Universal SSL
on again and Cloudflare's CAs in names.json; the looks' expectations (a proxied name is then right, and HSTS comes from the zone
setting); and each copy's own wall, which only its cloud can hold.

```bash
./checks.sh   # everything that can be tested without Cloudflare
```
