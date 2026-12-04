# cloud-labs

Part of the public portfolio of Luis Orozco.

Silent failures, made visible. The worst failures make no noise: a message handled twice, a total that drifts, a check
that passes for the wrong reason. The projects of this lab are built to catch them, on AWS, Azure and Google Cloud.
Nothing here counts as proven until a test that could have failed didn't.

This repo holds what the other projects stand on: how GitHub Actions gets short-lived access to the three clouds, the
checks of that access, and a site that shows what was found. The site runs on AWS and Azure. On Google Cloud there are
the access and its checks, and nothing is deployed there yet.

## The site

Built once, and served by two clouds:

- on AWS: https://d1uid3ba1puocj.cloudfront.net/
- on Azure: https://ashy-bush-02adbbb10.8.azurestaticapps.net/

Both get the same bytes once both deploys are approved; each deploy is approved on its own.
[Claims and their proof](https://d1uid3ba1puocj.cloudfront.net/proof/) says which claims are proven, and by which test.
[Live from GitHub](https://d1uid3ba1puocj.cloudfront.net/live/) shows what GitHub's scheduler and the pipelines of
cloud-labs did, and what they should have done and did not.

## What lives where

| Folder | What it is |
|---|---|
| [bootstrap](bootstrap) | How GitHub Actions gets short-lived access to AWS, Azure and Google Cloud, which identities there are and what each may do, where Terraform state lives, and the night run |
| [site](site) | The site, with its two deploys and their tests |
| [live](live) | The receiver of GitHub's news of each run, for the page `/live/`: webhook-platform on Azure, in one container, staying through the night like the site and live-aws, with its automatic stop. Live since 3 December 2026; the stop was rehearsed |
| [live-aws](live-aws) | The same receiver for the AWS copy of the site: webhook-platform's function on AWS Lambda, with a table, a secret and a stop of its own, and nothing shared with Azure. Live since 3 December 2026; the stop was rehearsed |
| [.github/workflows](.github/workflows) | What GitHub runs: the checks of a pull request, the sign-in test, the night run, the check of the costs, and the site's deploy |
| [stacks.json](stacks.json) | Every stack, the clouds it is on, and whether it stays or is destroyed |

The night run compares the states with `stacks.json`, checks where each identity's rights end, and checks that the rules
on GitHub are still in place. It destroys nothing yet.

Every apply needs a person: from GitHub, only jobs in the `production` environment may deploy, and that environment
waits for a reviewer. Nothing is deployed from a pull request. The bootstrap itself is applied by hand, with `run.sh`.

## Who made it

Directed and approved by Luis Orozco. Code, tests and texts are written by Claude, an AI agent that proposes its changes
under an identity of its own.

## Licence

[Apache 2.0](LICENSE). Whoever passes it on must include [NOTICE](NOTICE). The code and fonts of others that the site
serves come with their own licences, at `/builds/third-party.txt` on both addresses.

The service icons in the blueprints are Amazon Web Services', Microsoft's and Google's, unchanged in
`site/pages/public/icons/`, and stay under their owners' terms, also listed in `/builds/third-party.txt`.
