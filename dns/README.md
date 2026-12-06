# The domain

The owner's domain, `oplf.dev`, is registered with Cloudflare's registrar, and its zone is on Cloudflare's DNS. This folder holds
what is in the zone and two looks at it. The domain stands in [names.json](names.json) and as the stack's default; a test keeps
the two the same. The front door will be at the apex, decided later; the copies are at `aws.`, `azure.` and `gcp.oplf.dev`.

Nothing here is applied yet, and no workflow runs it: agents do not change `.github/workflows`, so the jobs are for the owner to
add (see the end of this page).

## What the stack makes ([infra](infra))

| Part | What |
|---|---|
| DNSSEC | On. The registrar is Cloudflare's own, so it puts the DS record at the registry by itself |
| Always HTTPS, TLS 1.2 at least | Zone settings. They hold only for what Cloudflare itself serves, that is, a proxied record. No record is proxied today, so for each copy it is its own cloud's settings that count (see the site's deploys) |
| Cloudflare's own certificate (Universal SSL) | Off. While it is on, Cloudflare adds CAA records for its own CAs, wildcards too, to any zone with CAA records, and they do not show in its API |
| Proofs | The records that a cloud asks for to prove the name is the owner's, at first and at each renewal: ACM's CNAME under `aws.`, Firebase's TXT (the variable `proofs`) |
| CAA | Only the CAs that the three clouds' own certificates come from may issue for the domain and every name under it, and none may issue a wildcard: [names.json](names.json) |
| `aws.`, `azure.`, `gcp.` | A name for each copy of the site, made only once the copy answers for it (the variable `copies`). Not proxied, so each cloud serves its own certificate |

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
| Google | A | the address that Firebase gives for the name | have the name added to the Firebase site, with the TXT that it asks for as a proof |

## State

In the AWS state bucket, under `cloud-labs-dns/`, which is a prefix of its own:

- The bucket's policy already keeps every role of cloud-labs, the night's included, to `cloud-labs/` and `cloud-labs-live/`, so
  no night and no deploy of another stack can reach it.
- It needs no new place to keep, pay for or guard: versioning, encryption, the lock file and the bucket's policy are there.
- The state holds no secret: the zone's settings and records, which anyone can ask the DNS for, the DS record, which is public,
  and what Cloudflare says of the zone, which includes the ids of the zone and of the owner's Cloudflare account.
- Not on Cloudflare (R2): that would need a token with rights on the account, not on one zone, beside the one that changes
  the zone. And the state should not sit with the thing it describes, behind the same token.

What it still needs, in the bootstrap: a role `gha-cloud-labs-dns` that only a job of this repo in the environment `dns`, on
`main`, can use, which may read and write `cloud-labs-dns/*` and nothing else of AWS, and a line in the bucket's policy that
keeps it there. That is the next pull request, after this one.

## Claim `no-dangling-names` ([look/names.py](look/names.py))

A name that points at a distribution, a static web app or an address that is gone can be taken over by whoever makes one under
the same host next: they then serve their page under the owner's domain, and nothing says so. The look reads every record in
the zone and is red if a record is there that the stack does not make (a cloud's proof counts once the stack makes it), if a record of the stack is missing or differs, if a copy's
name is proxied, if a CNAME's target is not found by two resolvers of two companies, or if a name does not serve the same
`/files.txt` as its copy does at its cloud's own address. That last one says the name reaches our copy; whether that copy is
the build of `main` is the site's own look. A look that could not read the zone is red as well.
[test_looks.py](look/test_looks.py) holds the cases that must be red, such as a CNAME whose distribution is gone.

## The daily look ([look/daily.py](look/daily.py))

As any visitor sees it, with no token: DNSSEC (a DS record at the registry, and validated answers), CAA (exactly the records of
the stack), and HSTS (every copy's name asks browsers to keep to HTTPS for at least a year). Each is asked of the same two
resolvers. With no copy named yet it is red, because it checked no name.

## The token

Cloudflare's token for the stack may only do this, for this one zone: Zone Read, DNS Write (records and DNSSEC), Zone Settings
Write (always HTTPS, TLS), and SSL and Certificates Write (Universal SSL off). The looks take another, which may only read: Zone Read and DNS Read. Each is a secret of the environment
`dns`, never in a variable of Terraform, so it is in no plan and no state.

## What the owner adds

- The environment `dns`: approval by the owner for every job, `main` only; the two tokens as secrets;
  `DNS_COPIES` (and `DNS_HOMES` for Google's copy) once a copy answers for its name, and `DNS_PROOFS` as the clouds ask.
- A workflow that plans and, after approval, applies [infra](infra), and a morning job that runs both looks.

```bash
./checks.sh   # everything that can be tested without Cloudflare
```
