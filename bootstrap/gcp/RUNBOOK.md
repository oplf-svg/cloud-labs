# Google Cloud runbook

Run once, as Owner of both projects, in Cloud Shell. Nothing here needs a key, and GitHub plays no part in it.

The environment `site` of cloud-labs must exist before this folder's `site` files are merged into `main`, and so before this
runs: [the site's identity](../README.md#the-sites-identity).

| You run | It creates | Where | Cost |
|---|---|---|---|
| `terraform apply`, once | 1 workload identity pool and provider | bootstrap project | Free |
| | 1 Cloud Storage bucket for state: encrypted, versioned, public access blocked | bootstrap project | Under 0.05 USD a month |
| | 1 empty BigQuery dataset for Google's billing export, 1 custom role on it | bootstrap project | Free until 10 GB |
| | 6 custom roles, 41 project grants, 2 views of logs with 1 grant each | the project the repos deploy into | Free |
| | 5 service accounts, 5 custom roles, 27 grants, 1 empty secret, 1 topic, 2 notification channels, 1 budget (about 5 USD a month, in the account's currency) | `showcase-live` (the receiver) | Free by itself |
| | 1 service account `site-deploy` that may publish to Firebase Hosting; cloud-labs' site deploy may become it, from the environment `site` or `production` | `showcase-site` (no billing) | Free, and can never cost anything |

You need two projects: the one the repos deploy into, and one that holds only the trust and the state. Some of Google's
own service agents can read every bucket in their project and run code for whoever asks, and a bucket cannot refuse
them. A project is free.

## The short way

Open the Google Cloud console and start **Cloud Shell**. Both projects have to exist first, see step 4. This does every
step below. It shows the plan and asks before it creates anything, and it can be run again if it stops.

```bash
[ -d ~/cloud-labs ] || git clone https://github.com/oplf-svg/cloud-labs.git ~/cloud-labs; git -C ~/cloud-labs pull --ff-only && ~/cloud-labs/bootstrap/scripts/run.sh gcp
```

It asks for the four project ids: the two above, and the two of the Google showcase (`TF_VAR_site_project_id`,
`TF_VAR_live_project_id`). It stops if the site's project is linked to billing, or if any two of the four are the same.

Then follow [Hand it to GitHub](#hand-it-to-github). The rest of this page is for checking, changing and undoing it, or
for doing it by hand.

## Run it by hand

1. Open the Google Cloud console and start **Cloud Shell**. Allow it to use your account if it asks.

2. Get the code. Check that the commit shown is the one you reviewed.

   ```bash
   [ -d ~/cloud-labs ] || git clone https://github.com/oplf-svg/cloud-labs.git ~/cloud-labs
   cd ~/cloud-labs/bootstrap/gcp && git pull --ff-only && git log -1 --format='%H %s'
   ```

3. Check the GitHub side. Stop unless all five repos print `ok`.

   ```bash
   python3 ../scripts/github_checks.py environments
   ```

4. Set both project ids, with yours in place of `PROJECT_ID` and `BOOTSTRAP_PROJECT_ID`.

   ```bash
   export TF_VAR_project_id=PROJECT_ID TF_VAR_bootstrap_project_id=BOOTSTRAP_PROJECT_ID
   ```

   If the bootstrap project does not exist yet, create it and link it to your billing account. The first line shows the
   account's id, to put in place of `BILLING_ID`.

   ```bash
   gcloud billing accounts list
   ```

   ```bash
   gcloud projects create "$TF_VAR_bootstrap_project_id" && gcloud billing projects link "$TF_VAR_bootstrap_project_id" --billing-account=BILLING_ID
   ```

   This must print `True` twice.

   ```bash
   for p in "$TF_VAR_project_id" "$TF_VAR_bootstrap_project_id"; do gcloud billing projects describe "$p" --format='value(billingEnabled)'; done
   ```

5. Turn on the APIs, and get Terraform.

   ```bash
   gcloud services enable bigquery.googleapis.com cloudresourcemanager.googleapis.com iam.googleapis.com storage.googleapis.com sts.googleapis.com --project "$TF_VAR_bootstrap_project_id"
   gcloud services enable $(jq -r '.deploy[] + ".googleapis.com"' services.json) --project "$TF_VAR_project_id"
   ```

   ```bash
   ../scripts/install-terraform.sh /tmp/tf-bin
   export PATH=/tmp/tf-bin:$PATH TF_DATA_DIR=/tmp/tf-gcp
   ```

6. Turning on Compute Engine created a default service account. In a project without an organization it gets the Editor
   role, and pipelines could run workloads as it, so take the role away. If it says `not found`, wait a minute and run
   the check for Editor under "Check it".

   ```bash
   gcloud projects remove-iam-policy-binding "$TF_VAR_project_id" --condition=None --role=roles/editor --member="serviceAccount:$(gcloud projects describe "$TF_VAR_project_id" --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
   ```

   It also created a network called `default` that lets SSH and RDP in from the whole internet. Nothing is reachable
   until a machine is put in it. In a project that had no Compute Engine before, you can delete it:

   ```bash
   gcloud compute firewall-rules list --project "$TF_VAR_project_id" --filter='network~/default$' --format='value(name)' | xargs -r gcloud compute firewall-rules delete --project "$TF_VAR_project_id" --quiet
   gcloud compute networks delete default --project "$TF_VAR_project_id"
   ```

7. Plan. It must end with `Plan: 59 to add, 0 to change, 0 to destroy.` If an API says it is not enabled yet, wait a
   minute and try again.

   ```bash
   terraform init -lockfile=readonly && terraform plan -out=tfplan
   ```

8. Apply, and move the state into the new bucket straight away.

   ```bash
   terraform apply tfplan && terraform output -raw backend_tf > backend.tf && terraform init -lockfile=readonly -migrate-state -force-copy
   ```

   If the apply stops halfway, for example because the new pool is not known everywhere yet, keep the shell open, wait a
   minute and repeat from `terraform plan -out=tfplan` in step 7. What exists already is not created twice, so the
   number is smaller.

9. Check that the state is in the bucket, then remove the local copy. The count must be 52.

   ```bash
   terraform state list | wc -l
   ```

   ```bash
   rm -f terraform.tfstate terraform.tfstate.backup tfplan && terraform plan
   ```

   The plan must say `No changes`.

## Check it

Every subject Google Cloud trusts, against the four lists in this repo:

```bash
diff <(jq -r '.[][]' ../subjects.json ../cost.json ../live-gcp.json ../site.json | sort) <(gcloud iam workload-identity-pools providers describe github --workload-identity-pool=github-actions --location=global --project "$TF_VAR_bootstrap_project_id" --format='value(attributeCondition)' | grep -o 'repo:[^"]*' | sort) && echo "18 subjects match"
```

The bucket: public access prevention `enforced`, uniform access and versioning `true`. In the access list, the only
members are the bootstrap project's owner and principals from the `github-actions` pool.

```bash
B=$(terraform output -raw state_bucket); gcloud storage buckets describe "gs://$B" --format='yaml(public_access_prevention, uniform_bucket_level_access, versioning_enabled, soft_delete_policy)'; gcloud storage buckets get-iam-policy "gs://$B" --format='value(bindings.members)'
```

Nobody runs workloads as Editor. The only service account this may list ends in `@cloudservices.gserviceaccount.com`,
which belongs to Google and cannot be used by a workload. Take Editor away from any other, as in step 6. Look again
after a repo turns on a new Google service: App Engine, for one, brings an account ending in
`@appspot.gserviceaccount.com`.

```bash
gcloud projects get-iam-policy "$TF_VAR_project_id" --flatten='bindings[].members' --filter='bindings.role=roles/editor' --format='value(bindings.members)'
```

## Hand it to GitHub

This prints what the repos need: ids and names, no passwords. Copy all of it. `run.sh` prints it too.

```bash
terraform output -json github_secrets | fold -w 100; echo
```

On your own computer, in your clone of this repo, with that in the clipboard:

```bash
pbpaste | python3 bootstrap/scripts/load_secrets.py
```

It checks every value, lists the names it will set, never shows a value, and asks before it writes.

## The Google showcase

Two projects that the owner makes by hand, in which no tier of the night has any role: `showcase-site` (no billing account,
so Firebase's free plan with its hard limits is all it can use) and `showcase-live` (the receiver, with billing). `run.sh`
turns on their services from `services.json` (`site` and `live`). Then, by hand, once:

1. **The secret's value.** It is made empty. In the second Mac user, with the value from the Keychain on standard input:
   `gcloud secrets versions add live-receiver-github-secret --data-file=- --project "$TF_VAR_live_project_id"`. No deploy,
   state or plan ever holds it.
2. **The spend cap**, if Google offers one for the project: in the console, **Billing**, the project `showcase-live`, its cap
   at about 5 USD in the account's currency. Terraform's provider has no resource for it that has been read here.
   **The budget** only mails, at half and at all. It is in the billing account's own currency, which need not be USD:
   `run.sh` reads that currency from the account, shows it, and asks for the amount in it (`TF_VAR_live_budget`, a whole
   amount; for example about 18,000 in COP). Google refuses the budget in any other currency.
3. **The night.** cloud-labs' night on Google checks that it is refused the Cloud Run services of `showcase-live`. It reads
   the project from `GCP_SHOWCASE_PROJECT_ID` (environment `nightly-destroy`; nothing of the night names the live feed),
   which the workflow has to pass: one line by the owner in `.github/workflows/nightly-destroy.yml`, in the Google job's
   `env`. Until then that night is red, and says why.
4. **The end.** `stacks.json` gives `live-gcp` an end date (`until`). From the day after it, the night on Google is red until
   both projects are deleted (console, **IAM & Admin**, **Settings**, **Shut down**) and the stack is taken out of
   `stacks.json`.

Cloud Run and Firebase Hosting take no token of a federated identity directly (Google's list of services that support
federation's direct access). So in the two projects GitHub's identities hold nothing themselves: each may only become one
service account (`roles/iam.workloadIdentityUser`, through the IAM Credentials API, which `run.sh` turns on).

| GitHub identity | Becomes | Which may |
|---|---|---|
| the live feed's deploy (`live-gcp.json`, environment `live-gcp`) | `live-deploy` | manage Cloud Run services (`run.developer`), Firestore (`datastore.owner`), the secret's metadata (never its value), Monitoring's alerts (it reads the two channels, which are made here), Pub/Sub (`pubsub.editor`), Eventarc (`eventarc.developer`) and Workflows (`workflows.editor`); hand each of the three accounts below to its part; set a policy on Cloud Run services only (`run.services.setIamPolicy`, which Google asks for to switch Cloud Run's invoker check off: GitHub cannot sign in to Google, so its signature is the wall); change its state under `cloud-labs-live-gcp/` |
| cloud-labs' site deploy (environment `production`) | `site-deploy`, in `showcase-site` | publish to Firebase Hosting (`firebasehosting.admin`), and nothing else |
| cloud-labs' plan (environment `plan`) | `live-look` | read the configuration: Cloud Run, Firestore's databases and indexes, Monitoring, Eventarc, Workflows, the secret's metadata; read and count Firestore's documents, for the check before each deploy that each stored delivery was worked on once (never the secret's value); read the state under `cloud-labs-live-gcp/` |

None of these roles makes a role or a key, or turns a service on or off. No repo's own state prefix covers
`cloud-labs-live-gcp/`. The three accounts of the receiver's parts:

| Account | May |
|---|---|
| `live-receiver` | read its one secret; use Firestore (`datastore.user`) |
| `live-stop` | get and update Cloud Run services, and see their operations (the project holds one, `live-receiver`; Cloud Run takes no condition on a name); act as `live-receiver`, which Cloud Run asks of whoever updates it |
| `live-trigger` | start workflows (`workflows.invoker`); take Eventarc's events |

Two notification channels: `live-mail` (the address asked at run time) and `live-stop` (Pub/Sub, to the topic `live-stop`).
Google makes Monitoring's own account with the first Pub/Sub channel, and that account may publish to the topic. If Google is
slower than the grant, the first run stops there: run `run.sh gcp` again.

## Costs

Google writes costs only where you tell it to, and fills in no past for a dataset in London. So switch it on before the
first stack: in the console, **Billing**, **Billing export**, **BigQuery export**, **Standard usage cost**, with the
bootstrap project and the dataset `billing_export`. Google makes its own export account an owner of the dataset. Leave
that there, or the export stops. The first rows take some hours. They hold the costs of every project on the billing
account. `check_cost.py gcp` is red at its first run after three to four days without a change of the table. After a move to
another billing account it stays red because of the old one's table. Google does not write old costs again, so copy that table
to another dataset before anybody deletes it here.

## Run it again later

`run.sh` carries out what has changed here since, for example in [subjects.json](../subjects.json). It shows the plan,
asks, and stops if something would be deleted or replaced. Everything that a new subject or a new permission touches
changes in place. Google takes some minutes to use a changed provider everywhere. It passes no variables and takes back
what one of them had added, so first export every variable you ever set, as in `export TF_VAR_destroy_extra='["..."]'`.

By hand, for example to pass `-var 'destroy_extra=["..."]'`: pass every variable you ever set, each time, because
leaving one out undoes it. Do steps 2 to 5, then:

```bash
B=$(gcloud storage buckets list --project "$TF_VAR_bootstrap_project_id" --filter='name~^tfstate-' --format='value(name)' | head -1)
printf 'terraform {\n  backend "gcs" {}\n}\n' > backend.tf
terraform init -lockfile=readonly -backend-config="bucket=$B" -backend-config=prefix=bootstrap
terraform plan
```

## Undo it

Destroy every repo's own stacks first. Once the pool is gone, GitHub cannot.

1. Do "Run it again later", so that Terraform has the state.

2. Switch the billing export off in the console and delete the tables in the dataset `billing_export`: Terraform deletes
   it only when it is empty. Then bring the state back to Cloud Shell and allow the bucket and the dataset to be
   deleted. The last line leaves the bucket's access list in place until the bucket itself goes, because it is what
   gives you access to the contents.

   ```bash
   rm backend.tf && terraform init -lockfile=readonly -migrate-state -force-copy
   sed -i 's/prevent_destroy = true/prevent_destroy = false/' cost.tf state.tf
   terraform apply -var allow_state_deletion=true
   terraform state rm google_storage_bucket_iam_policy.state
   ```

3. Destroy. This also deletes the state of every repo.

   ```bash
   terraform destroy -var allow_state_deletion=true
   ```

Google keeps a deleted pool's id for 30 days and a deleted role's id for up to 44. To rebuild sooner, pass
`-var pool_id=github-actions-2`, now and every time after. Terraform can bring the roles back within 7 days. The APIs
stay on and the bootstrap project stays, which is free.
