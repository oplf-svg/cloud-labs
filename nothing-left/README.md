# nothing-left

One empty thing on each cloud, for the night to destroy. It is meant to test the claim that the night leaves nothing.
It has not run against a cloud yet.

| Cloud | What | What it costs |
|---|---|---|
| [aws](infra/aws) | An empty S3 bucket in London, closed to the public as S3 closes every new bucket | Nothing while it is empty |
| [azure](infra/azure) | A network security group without rules or network, in `rg-cloud-labs`, in London | Nothing |
| [gcp](infra/gcp) | An empty Cloud Storage bucket in London, closed to the public, that keeps nothing deleted | Nothing while it is empty |

[stacks.json](../stacks.json) says that the night destroys it. Once it is built, [night.py](../bootstrap/scripts/night.py)
finds its state under this repo's own name each night, runs `terraform destroy` with the identity that can read and delete
and may write and lock only this repo's states, and lists the state again. A state with anything left in it makes the night
red. Without a state there is nothing to destroy, and the night says nothing about it. Terraform's own words stay out of
the public log.

## What is not done yet

- **Nothing is built.** The stack is built by day with `apply`, which needs a job in `production`, and so a workflow
  file and an approval each time. Workflow files go through the owner. Until then, there is no state, and the night has
  nothing to destroy.
- **The state is the only witness.** The night trusts what Terraform reads back. It does not yet ask each cloud
  separately whether the bucket or group is gone.
- **What was made without Terraform** is not seen here. That is for the budget alerts.
- **The code here runs with the night's keys.** Terraform runs these folders as they are on `main`, so a change to them is
  read like any other before it is merged.

## Checks

[checks.sh](checks.sh) runs, for each cloud, `terraform fmt`, `validate` and `test` against a stand-in for the cloud.
CI runs it on every pull request.
