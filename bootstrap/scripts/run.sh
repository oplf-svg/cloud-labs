#!/usr/bin/env bash
# Runs one bootstrap from start to finish, in that cloud's Cloud Shell or on a Mac.
#
#   run.sh aws | azure | gcp
#
# It shows the plan and asks before it creates anything, and stops if the plan is not the expected
# one or would delete something. It can be run again at any time: it continues where an earlier run
# stopped, and carries out what has changed here since. The runbook next to each stack explains every
# step.
#
# On a Mac it only carries on what is there already. RUN_TMP is a folder for Terraform that nobody else
# can open, RUN_RESULTS a folder for a file that says how it went, without an id or a name, and RUN_CHECKED
# a file in a closed folder that remembers for an hour that GitHub's side was right.
#
# The functions are called by name, as "${cloud}_setup", which shellcheck cannot see.
# shellcheck disable=SC2317,SC2329
set -euo pipefail

cloud=${1:-}
# expected: what a first run creates. live: the file that names this cloud's identity of the live feed, if it has one. extra: the
# files of other identities of cloud-labs on this cloud, if there are any (on AWS the domain's, for its state, on AWS and Azure the undo's, and on AWS the repair's and the arena's).
case "$cloud" in
  aws) expected=214 live=live-aws.json extra="dns.json undo.json repair.json arena.json site.json" ;;
  azure) expected=123 live=live.json extra="undo.json site.json" ;;
  gcp) expected=105 live=live-gcp.json extra="site.json" ;;
  *)
    echo "usage: run.sh aws | azure | gcp" >&2
    exit 2
    ;;
esac

scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$scripts/../$cloud"
system=$(uname -s)
if [ "$system" = Darwin ]; then
  # This user's own tools and Apple's. Other folders of a Mac belong to its administrators, and so to every program that
  # runs as one of them. DEVELOPER_DIR is where Apple's git and python3 look, and not in /Applications.
  export PATH="$HOME/tools/bin:/usr/bin:/bin:/usr/sbin:/sbin" DEVELOPER_DIR=/Library/Developer/CommandLineTools
fi
terminal=${RUN_TERMINAL:-/dev/tty}
result=""
made=""
ending=stopped
trap 'rm -rf tfplan ${made:+"$made"}; note "ended: $(date -u +%Y-%m-%dT%H:%MZ), $ending"' EXIT

# Only words of this script's own ever get into the result.
note() {
  if [ -n "$result" ]; then printf '%s\n' "$*" >> "$result"; fi
}

step() {
  printf '\n== %s\n' "$*"
  note "step: $*"
}

stop() {
  # Where something was changed before Terraform came, a stop must not deny it.
  printf '\nSTOPPED: %s\n' "${*/Nothing was changed./${already:-Nothing was changed.}}" >&2
  exit 1
}

# Throws away what was typed before a question is on the screen. It cannot be an answer to it.
forget_typing() {
  python3 -c 'import termios; termios.tcflush(0, termios.TCIFLUSH)' 2> /dev/null < "$terminal" || true
}

confirm() {
  local answer=""
  forget_typing
  printf '\n%s\nType yes to go on: ' "$1"
  read -r answer < "$terminal" || true
  [ "$answer" = yes ]
}

ask() {
  local answer=""
  forget_typing
  printf '%s' "$1" >&2
  read -r answer < "$terminal" || true
  printf '%s' "$answer"
}

# Whether a folder is this user's, and nobody else can look into it.
closed() {
  python3 -c 'import os, sys; s = os.lstat(sys.argv[1]); sys.exit(s.st_uid != os.getuid() or s.st_mode & 0o170077 != 0o040000)' "$1"
}

# Makes a new file that everybody may read, in a folder that only this user can change. Whoever else could change it
# could put a link there, and so choose what is written over.
open_result() {
  python3 - "$1" "$cloud" << 'EOF'
import os, stat, sys, time
folder = sys.argv[1]
try:
    os.mkdir(folder)
    os.chmod(folder, 0o755)
except FileExistsError:
    pass
about = os.lstat(folder)
if not stat.S_ISDIR(about.st_mode) or about.st_uid != os.getuid() or about.st_mode & 0o022:
    sys.exit(1)
file = os.path.join(folder, time.strftime("%Y-%m-%dT%H%M%SZ-", time.gmtime()) + sys.argv[2] + ".txt")
os.fchmod(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW), 0o644)
print(file)
EOF
}

# checked look FILE: whether the same check has found GitHub's side right within this hour, with the same lists. checked
# keep FILE: that it has. Every look asks GitHub 48 questions, and it answers 60 an hour to one address.
checked() {
  python3 - "$1" "$2" "$scripts/github_checks.py" "$scripts"/../*.json << 'EOF'
import hashlib, os, stat, sys, time
what, file, *sources = sys.argv[1:]
mark = hashlib.sha256(b"".join(open(source, "rb").read() for source in sources)).hexdigest()
if what == "keep":
    os.umask(0o077)
    with open(file, "w") as out:
        out.write(mark)
    sys.exit()
about = os.lstat(file)
own = stat.S_ISREG(about.st_mode) and about.st_uid == os.getuid() and not about.st_mode & 0o077
sys.exit(not (own and 0 <= time.time() - about.st_mtime < 3600 and open(file).read() == mark))
EOF
}

# ---- What differs per cloud ----------------------------------------------------------------------
# <cloud>_setup     signs in, sets the variables, "where" and "bucket" (empty if there is none yet)
# <cloud>_fresh     checks that nothing is in the way of a first run
# <cloud>_has_state true if the bucket already holds this stack's state
# <cloud>_backend   prints the backend block for that bucket
# <cloud>_subjects  prints every subject the cloud trusts
# <cloud>_last      a last check of its own

where=""
bucket=""

aws_setup() {
  local identity
  identity=$(aws sts get-caller-identity --query Arn --output text) || stop "AWS does not answer. Are you signed in?"
  TF_VAR_account_id=$(aws sts get-caller-identity --query Account --output text)
  export TF_VAR_account_id
  where="AWS account $TF_VAR_account_id, signed in as $identity"
  bucket=$(aws s3api list-buckets --query "Buckets[?starts_with(Name, 'tfstate-')].Name | [0]" --output text)
  if [ "$bucket" = None ]; then bucket=""; fi
}

aws_fresh() {
  local providers
  providers=$(aws iam list-open-id-connect-providers --output text) ||
    stop "This account may not work with identity providers, so it cannot trust GitHub. Nothing was changed. See \"Which account\" in the runbook."
  if grep -q token.actions.githubusercontent.com <<< "$providers"; then
    stop "This account already trusts GitHub, but there is no state bucket. See step 5 of the runbook."
  fi
  aws ec2 describe-availability-zones --region eu-west-2 > /dev/null ||
    stop "This account may not use London (eu-west-2). Nothing was changed. See \"Which account\" in the runbook."
}

aws_has_state() {
  aws s3api head-object --bucket "$bucket" --key bootstrap/terraform.tfstate > /dev/null 2>&1
}

aws_backend() {
  cat << EOF
terraform {
  backend "s3" {
    bucket       = "$bucket"
    key          = "bootstrap/terraform.tfstate"
    region       = "eu-west-2"
    encrypt      = true
    use_lockfile = true
  }
}
EOF
}

aws_subjects() {
  aws iam list-roles --output json | jq -r '.Roles[].AssumeRolePolicyDocument.Statement
    | if type == "array" then .[] else . end
    | select(tostring | contains("token.actions.githubusercontent.com"))
    | .Condition.StringEquals["token.actions.githubusercontent.com:sub"] // "a role without one exact subject"'
}

# The arena's public address (aws/arena.tf): a firewall with a limit by address, CloudFront's Free plan, and only then switched on.
# The firewall is made here, after a yes, and removed again if AWS does not give the plan: without one it is billed by the month.
# The most requests from one address in five minutes: two tabs that follow a round ask about 76 times.
ARENA_MOST=90
ARENA_FIREWALL=cloud-labs-arena-door

arena_plans() {
  aws pricing-plan-manager list-subscriptions --region us-east-1 --output json ||
    stop "The plans of the distributions could not be read. Update the AWS CLI and run the same command again."
}

# Only a plan that is ACTIVE covers the distribution. These states are on their way to it, and are waited for. Every other one,
# also FAILED and one that is not known here, is no plan.
ARENA_ACTIVE='"ACTIVE"'
ARENA_COMING='"ACTIVE","PENDING_APPROVAL","SYNC_IN_PROGRESS"'

# $1 the distribution, $2 the plans, $3 the states that count.
arena_planned() {
  jq -e --arg arn "$1" --argjson states "[$3]" 'any(.subscriptionSummaries[]?; (.status as $status | $states | index($status)) and any(.resourceArns[]?; . == $arn))' <<< "$2" > /dev/null
}

arena_firewall() {
  aws wafv2 list-web-acls --scope CLOUDFRONT --region us-east-1 --query "WebACLs[?Name=='$ARENA_FIREWALL'].ARN" --output text ||
    stop "The firewalls could not be read. Run the same command again."
}

# $1 the distribution's id, $2 its firewall or nothing, $3 true to switch it on. It is never switched off here.
arena_set() {
  local settings
  settings=$(aws cloudfront get-distribution-config --id "$1" --output json) || return 1
  jq --arg acl "$2" --argjson on "$3" '.DistributionConfig | .WebACLId = $acl | .Enabled = (.Enabled or $on)' <<< "$settings" > "$work/distribution.json" || return 1
  aws cloudfront update-distribution --id "$1" --if-match "$(jq -r .ETag <<< "$settings")" --distribution-config "file://$work/distribution.json" > /dev/null || return 1
  rm -f "$work/distribution.json"
}

# Takes the firewall off the distribution and deletes it. CloudFront needs minutes to let go of it.
arena_remove_firewall() {
  local token tries=0
  # $1 is empty where there is no distribution to take it off.
  if [ -z "$1" ] || arena_set "$1" "" false; then
    while [ "$tries" -le 60 ]; do
      token=$(aws wafv2 get-web-acl --scope CLOUDFRONT --region us-east-1 --name "$ARENA_FIREWALL" --id "${2##*/}" --query LockToken --output text) &&
        aws wafv2 delete-web-acl --scope CLOUDFRONT --region us-east-1 --name "$ARENA_FIREWALL" --id "${2##*/}" --lock-token "$token" > /dev/null 2>&1 &&
        return 0
      tries=$((tries + 1))
      sleep "${RUN_WAIT:-10}"
    done
  fi
  stop "The firewall $ARENA_FIREWALL is still there without a plan, and is billed by the month (about 6 USD). Run the same command again: without a yes it removes it."
}

# $1 the distribution's id or nothing, $2 the firewall that no plan covers.
arena_offer_removal() {
  if confirm "The firewall $ARENA_FIREWALL is there without a plan, and is billed by the month (about 6 USD). Remove it?"; then
    arena_remove_firewall "$1" "$2"
    note "the arena's firewall without a plan is removed"
  else
    note "the arena's firewall without a plan stays, and is billed"
  fi
}

arena_address() {
  local found id enabled arn attached acl plans rules auth asked=no waited=0
  found=$(aws cloudfront list-distributions --query "DistributionList.Items[?Comment=='cloud-labs arena door'].[Id,Enabled,ARN,WebACLId]" --output text) ||
    stop "The distributions could not be read. Run the same command again."
  read -r id enabled arn attached <<< "$found" || true
  # Looked for by its name before anything else: a run that stopped half way may have left it, and nothing else would say so.
  acl=$(arena_firewall)
  [ "$acl" != None ] || acl=""
  if [ -z "${id:-}" ] || [ "$id" = None ]; then
    [ -z "$acl" ] || arena_offer_removal "" "$acl"
    return 0
  fi
  plans=$(arena_plans)
  if ! arena_planned "$arn" "$plans" "$ARENA_COMING"; then
    [ -z "$acl" ] || echo "An earlier run left the firewall $ARENA_FIREWALL without a plan, and it is billed by the month (about 6 USD). A yes to the next question puts it on the plan; anything else removes it."
    [ "$enabled" != True ] ||
      stop "The arena's public address is on without a flat-rate plan: CloudFront would bill every request. Switch its distribution off in the console, and run this again."
    auth=$(aws lambda get-function-url-config --region eu-west-2 --function-name arena-door --query AuthType --output text) ||
      stop "The address of arena-door could not be read. Run the same command again."
    if [ "$auth" != AWS_IAM ]; then
      [ -z "$acl" ] || arena_offer_removal "$id" "$acl"
      echo "The arena's public address waits for the arena's deploy. Run the same command again after it."
      note "the arena's address waits for the deploy"
      return 0
    fi
    asked=yes
    if ! confirm "Switch the arena's public address on? It gets a firewall with a limit by address and CloudFront's Free plan (0 USD a month), and that accepts AWS's terms for the plan."; then
      [ -z "$acl" ] || arena_remove_firewall "$id" "$acl"
      echo "The arena's public address stays off, and nothing of it costs anything. Run the same command again to switch it on."
      note "the arena's address stays off"
      return 0
    fi
    if [ -z "$acl" ]; then
      rules='[{"Name":"one-address","Priority":0,"Action":{"Block":{}},"Statement":{"RateBasedStatement":{"Limit":'$ARENA_MOST',"AggregateKeyType":"IP","EvaluationWindowSec":300}},"VisibilityConfig":{"SampledRequestsEnabled":false,"CloudWatchMetricsEnabled":true,"MetricName":"one-address"}}]'
      acl=$(aws wafv2 create-web-acl --scope CLOUDFRONT --region us-east-1 --name "$ARENA_FIREWALL" --default-action 'Allow={}' --rules "$rules" \
        --visibility-config "SampledRequestsEnabled=false,CloudWatchMetricsEnabled=true,MetricName=$ARENA_FIREWALL" --query Summary.ARN --output text) ||
        stop "The firewall could not be made. Run the same command again."
    fi
    if ! { arena_set "$id" "$acl" false && aws pricing-plan-manager create-subscription --region us-east-1 --plan-family CloudFront --plan-tier FREE --resource-arns "$arn" "$acl" > /dev/null; }; then
      # It may have been made although the answer was lost.
      plans=$(arena_plans)
      if ! arena_planned "$arn" "$plans" "$ARENA_COMING"; then
        arena_remove_firewall "$id" "$acl"
        echo "AWS did not put the arena's address on the Free plan (an account on the AWS Free Tier cannot, and an account may hold three). The firewall is removed again and the distribution stays off: it costs nothing, and the arena takes no starts from the site."
        note "AWS refused the plan of the arena's address"
        return 0
      fi
    fi
  fi
  until plans=$(arena_plans) && arena_planned "$arn" "$plans" "$ARENA_ACTIVE"; do
    waited=$((waited + 1))
    if [ "$waited" -gt 30 ]; then
      [ "$enabled" != True ] ||
        stop "The arena's public address is on and its flat-rate plan is not active: CloudFront would bill every request. Switch its distribution off in the console, and run this again."
      stop "The plan of the arena's address is not active yet. Run the same command again in a few minutes."
    fi
    sleep "${RUN_WAIT:-10}"
  done
  if [ "$enabled" != True ]; then
    if [ "$asked" = no ] && ! confirm "Switch the arena's public address on?"; then
      note "the arena's address stays off"
      return 0
    fi
    arena_set "$id" "$acl" true || stop "The arena's public address could not be switched on. Run the same command again."
  fi
  rules='{}'
  if [ -n "$acl" ]; then
    rules=$(aws wafv2 get-web-acl --scope CLOUDFRONT --region us-east-1 --name "$ARENA_FIREWALL" --id "${acl##*/}" --output json) ||
      stop "The firewall of the arena's address could not be read. Run the same command again."
  fi
  jq -e --argjson most "$ARENA_MOST" 'any(.WebACL.Rules[]?; (.Action | has("Block")?) and (.Statement.RateBasedStatement |
    . != null and .AggregateKeyType == "IP" and .Limit <= $most and (.EvaluationWindowSec // 300) == 300 and (has("ScopeDownStatement") | not)))' <<< "$rules" > /dev/null ||
    stop "The arena's public address is on and its firewall does not hold one address to at most $ARENA_MOST requests in five minutes. See \"The arena's public address\" in the runbook."
  echo "ok   the arena's public address: a plan, and a limit for each address"
  note "the arena's address has a plan and a limit by address"
}

aws_last() { arena_address; }

azure_setup() {
  local name user
  name=$(az account show --query name --output tsv) || stop "Azure does not answer. Run az login and start again."
  user=$(az account show --query user.name --output tsv)
  TF_VAR_subscription_id=$(az account show --query id --output tsv)
  export TF_VAR_subscription_id
  where="Azure subscription \"$name\", signed in as $user"
  bucket=$(az storage account list --resource-group rg-github-bootstrap --query '[0].name' --output tsv 2> /dev/null || true)
}

azure_fresh() {
  if [ "$(az group exists --name rg-github-bootstrap)" = true ]; then
    stop "An earlier run was cut off and its state is gone, so this cannot continue safely. See the runbook."
  fi
}

azure_has_state() {
  [ "$(az storage blob exists --account-name "$bucket" --container-name bootstrap --name terraform.tfstate --auth-mode login --query exists --output tsv 2> /dev/null)" = true ]
}

azure_backend() {
  cat << EOF
terraform {
  backend "azurerm" {
    storage_account_name = "$bucket"
    container_name       = "bootstrap"
    key                  = "terraform.tfstate"
    use_azuread_auth     = true
    use_cli              = true
  }
}
EOF
}

azure_subjects() {
  local identity
  for identity in $(az identity list --resource-group rg-github-bootstrap --query '[].name' --output tsv); do
    az identity federated-credential list --resource-group rg-github-bootstrap --identity-name "$identity" --query '[].subject' --output tsv
  done
}

azure_last() { :; }

gcp_editors() {
  gcloud projects get-iam-policy "$TF_VAR_project_id" --flatten='bindings[].members' --filter='bindings.role=roles/editor' \
    --format='value(bindings.members)' | grep '^serviceAccount:' | grep -v '@cloudservices.gserviceaccount.com$' || true
}

gcp_last() {
  local editors
  editors=$(gcp_editors)
  [ -z "$editors" ] || stop "These accounts have Editor again, see step 6 of the runbook: $editors"
}

gcp_setup() {
  local project number account apply policy role attempt
  TF_VAR_project_id=${TF_VAR_project_id:-$(ask "Id of the project that the repos deploy into: ")}
  TF_VAR_bootstrap_project_id=${TF_VAR_bootstrap_project_id:-$(ask "Id of the other, empty project for the trust and the state: ")}
  TF_VAR_site_project_id=${TF_VAR_site_project_id:-$(ask "Id of the showcase's project for the site, without billing: ")}
  TF_VAR_live_project_id=${TF_VAR_live_project_id:-$(ask "Id of the showcase's project for the receiver: ")}
  # Where the receiver's alerts are mailed. Only in Terraform's state, never in a file of the repo.
  TF_VAR_alert_mail=${TF_VAR_alert_mail:-$(ask "Mail address for the receiver's alerts: ")}
  export TF_VAR_project_id TF_VAR_bootstrap_project_id TF_VAR_site_project_id TF_VAR_live_project_id TF_VAR_alert_mail
  [ "$(printf '%s\n' "$TF_VAR_project_id" "$TF_VAR_bootstrap_project_id" "$TF_VAR_site_project_id" "$TF_VAR_live_project_id" | sort -u | wc -l | tr -d ' ')" = 4 ] ||
    stop "These have to be four different projects."

  for project in "$TF_VAR_project_id" "$TF_VAR_bootstrap_project_id" "$TF_VAR_live_project_id"; do
    if [ "$(gcloud billing projects describe "$project" --format='value(billingEnabled)')" != True ]; then
      stop "Project $project does not exist or is not linked to billing. See step 4 of the runbook."
    fi
  done
  # The site's project must never be able to cost anything: Firebase's free plan only, with its hard limits.
  # Google leaves billingEnabled out for a project that never had billing, so only True counts as linked.
  gcloud projects describe "$TF_VAR_site_project_id" --format='value(projectId)' > /dev/null || stop "Project $TF_VAR_site_project_id does not exist. Nothing was changed."
  if [ "$(gcloud billing projects describe "$TF_VAR_site_project_id" --format='value(billingEnabled)')" = True ]; then
    stop "Project $TF_VAR_site_project_id is linked to billing. It must not be: see the showcase's steps of the runbook. Nothing was changed."
  fi
  # The receiver's budget is in its billing account's own currency, which need not be USD. Google's answer is the currency.
  account=$(gcloud billing projects describe "$TF_VAR_live_project_id" --format='value(billingAccountName)')
  TF_VAR_live_budget_currency=$(gcloud billing accounts describe "${account#billingAccounts/}" --format='value(currencyCode)')
  [[ $TF_VAR_live_budget_currency =~ ^[A-Z]{3}$ ]] || stop "Google gave no currency for the receiver's billing account. Nothing was changed."
  TF_VAR_live_budget=${TF_VAR_live_budget:-$(ask "Monthly budget of the receiver's project, a whole amount in $TF_VAR_live_budget_currency (the account's currency; about 5 USD): ")}
  [[ $TF_VAR_live_budget =~ ^[1-9][0-9]*$ ]] || stop "The budget has to be a whole amount above 0. Nothing was changed."
  export TF_VAR_live_budget TF_VAR_live_budget_currency
  echo "Budget of the receiver's project: $TF_VAR_live_budget $TF_VAR_live_budget_currency a month."
  where="Google Cloud projects $TF_VAR_project_id, $TF_VAR_bootstrap_project_id, $TF_VAR_site_project_id and $TF_VAR_live_project_id"

  confirm "This turns on the Google APIs in services.json in four projects, and takes away in $TF_VAR_project_id: the Editor role of the default service account, and three roles of apply that it no longer has." || stop "Nothing was changed."
  already="Terraform has changed nothing, but the services are on and the roles stay away."
  # Terraform's calls are counted against the bootstrap project (user_project_override), so every service that the bootstrap
  # makes something through is on here too (services.json, "bootstrap"; test_google_services.py holds it to the .tf files).
  # Google refuses a call through a service that is off in that project, after the apply has made half of it.
  # shellcheck disable=SC2046
  gcloud services enable $(jq -r '.bootstrap[] + ".googleapis.com"' services.json) --project "$TF_VAR_bootstrap_project_id"
  # All that a stack may use: apply can turn on nothing else. The same for the showcase's two projects, where no pipeline can.
  # shellcheck disable=SC2046
  gcloud services enable $(jq -r '.deploy[] + ".googleapis.com"' services.json) --project "$TF_VAR_project_id"
  # shellcheck disable=SC2046
  gcloud services enable $(jq -r '.site[] + ".googleapis.com"' services.json) --project "$TF_VAR_site_project_id"
  # shellcheck disable=SC2046
  gcloud services enable $(jq -r '.live[] + ".googleapis.com"' services.json) --project "$TF_VAR_live_project_id"
  number=$(gcloud projects describe "$TF_VAR_project_id" --format='value(projectNumber)')
  account="$number-compute@developer.gserviceaccount.com"
  # Compute Engine creates it, and its Editor role, a moment after being turned on.
  for _ in 1 2 3 4 5 6; do
    if gcloud iam service-accounts describe "$account" --project "$TF_VAR_project_id" > /dev/null 2>&1; then break; fi
    sleep "${RUN_WAIT:-10}"
  done
  gcloud projects remove-iam-policy-binding "$TF_VAR_project_id" --condition=None --role=roles/editor \
    --member="serviceAccount:$account" > /dev/null 2>&1 || true
  # Terraform counts a role that is no longer granted as a deletion, and this script stops at every deletion. So it takes
  # them away itself. The next time it finds nothing to take.
  number=$(gcloud projects describe "$TF_VAR_bootstrap_project_id" --format='value(projectNumber)')
  apply="principalSet://iam.googleapis.com/projects/$number/locations/global/workloadIdentityPools/${TF_VAR_pool_id:-github-actions}/attribute.tier/apply"
  policy=$(gcloud projects get-iam-policy "$TF_VAR_project_id" --format=json)
  for role in roles/cloudkms.admin roles/monitoring.editor roles/serviceusage.serviceUsageAdmin; do
    if jq -e --arg role "$role" --arg member "$apply" 'any(.bindings[]; .role == $role and (has("condition") | not) and any(.members[]; . == $member))' <<< "$policy" > /dev/null; then
      # Google itself writes into the same policy while services are turned on.
      for attempt in 1 2 3 4; do
        [ "$attempt" != 4 ] || stop "Google did not take $role away from apply. Run the same command again."
        if gcloud projects remove-iam-policy-binding "$TF_VAR_project_id" --condition=None --role="$role" --member="$apply" > /dev/null; then break; fi
        sleep "${RUN_WAIT:-10}"
      done
    fi
  done
  gcp_last

  bucket=$(gcloud storage buckets list --project "$TF_VAR_bootstrap_project_id" --filter='name~^tfstate-' --format='value(name)' | head -n 1)
}

gcp_fresh() { :; }

gcp_has_state() {
  gcloud storage ls "gs://$bucket/bootstrap/default.tfstate" > /dev/null 2>&1
}

gcp_backend() {
  cat << EOF
terraform {
  backend "gcs" {
    bucket = "$bucket"
    prefix = "bootstrap"
  }
}
EOF
}

gcp_subjects() {
  gcloud iam workload-identity-pools providers describe github --workload-identity-pool="${TF_VAR_pool_id:-github-actions}" \
    --location=global --project "$TF_VAR_bootstrap_project_id" --format='value(attributeCondition)' | grep -o 'repo:[^"]*'
}

# ---- The run -------------------------------------------------------------------------------------

if [ "$system" = Darwin ]; then
  # All users of a Mac share /tmp, and what lies in this folder is run with your rights.
  if [ -z "${RUN_TMP:-}" ]; then made=$(mktemp -d); fi
  work=${RUN_TMP:-$made}
  closed "$work" || stop "RUN_TMP has to be a folder that only you can open. Nothing was changed."
else
  work=${RUN_TMP:-/tmp}
fi
if [ -n "${RUN_RESULTS:-}" ]; then
  result=$(open_result "$RUN_RESULTS" 2> /dev/null) || echo "No result is written: RUN_RESULTS is not a folder that only you can change."
fi
note "cloud: $cloud"
note "code: $(git -C "$scripts" rev-parse HEAD 2> /dev/null || echo 'not known')"
note "began: $(date -u +%Y-%m-%dT%H:%MZ)"

step "GitHub: the environments behind the trust"
code=0
remembered=${RUN_CHECKED:-}
if [ -n "$remembered" ] && ! closed "$(dirname "$remembered")" 2> /dev/null; then
  echo "RUN_CHECKED is not in a folder that only you can open, so nothing is remembered."
  remembered=""
fi
if [ -n "$remembered" ] && checked look "$remembered" 2> /dev/null; then
  echo "ok   it was right less than an hour ago"
  note "GitHub was right less than an hour ago"
else
  python3 "$scripts/github_checks.py" environments || code=$?
  if [ "$code" = 0 ] && [ -n "$remembered" ]; then checked keep "$remembered"; fi
fi
case "$code" in
  0) ;;
  3)
    if [ "$system" = Darwin ]; then
      confirm "GitHub answers no more questions from this address for up to an hour. Did this check print ok five times since the environments were last changed?" || stop "Start again in an hour. Nothing was changed."
    else
      confirm "Have you run that check somewhere else, for example on your own computer, and did it print ok five times?" || stop "Run it there first: python3 bootstrap/scripts/github_checks.py environments"
    fi
    ;;
  *) stop "Put the environments right first. Nothing was changed." ;;
esac

step "Terraform"
"$scripts/install-terraform.sh" "$work/tf-bin"
export PATH="$work/tf-bin:$PATH" TF_DATA_DIR="$work/tf-$cloud" TF_IN_AUTOMATION=1
# Forget where an earlier run kept its state. This finds it again below.
rm -f "$TF_DATA_DIR/terraform.tfstate"

step "Sign-in"
"${cloud}_setup"
echo "$where"

# The state is either still here, already in the bucket, or not there yet.
if [ -s terraform.tfstate ]; then
  step "An earlier run stopped halfway. Continuing with the state it left here."
  rm -f backend.tf
  local_state=yes
  first_run=no
elif [ -n "$bucket" ]; then
  "${cloud}_has_state" || stop "There is a state store ($bucket), but this stack's state is not in it or you cannot read it. Do not go on: see the runbook."
  "${cloud}_backend" > backend.tf
  local_state=no
  first_run=no
else
  # Until it is moved, the only state of a first run lies in this folder, which may be gone tomorrow.
  [ "$system" != Darwin ] || stop "There is no bootstrap in this place. Is it the right account? A first run belongs into that cloud's own shell. Nothing was changed."
  "${cloud}_fresh"
  rm -f backend.tf
  local_state=yes
  first_run=yes
fi

step "Plan"
terraform init -input=false -lockfile=readonly > /dev/null || stop "terraform init failed. Nothing was changed."
code=0
terraform plan -input=false -detailed-exitcode -out=tfplan || code=$?
[ "$code" = 0 ] || [ "$code" = 2 ] || stop "The plan failed. Nothing was changed."

counts=$(terraform show -json tfplan | python3 -c '
import json, sys
actions = [r["change"]["actions"] for r in json.load(sys.stdin).get("resource_changes", []) if r["mode"] == "managed"]
print(*(sum(verb in a for a in actions) for verb in ("create", "update", "delete")))
')
read -r create update delete <<< "$counts"
note "plan: $create to create, $update to change, $delete to delete"
# A plan that creates and changes nothing has new values for GitHub, or nothing at all.
new=no
if [ "$create" != 0 ] || { [ "$code" = 2 ] && [ "$update" = 0 ]; }; then new=yes; fi
[ "$delete" = 0 ] || stop "The plan would delete or replace $delete resource(s). Nothing was changed. See the runbook."
if [ "$first_run" = yes ] && [ "$create" != "$expected" ]; then
  stop "The plan would create $create resources and should create $expected. Nothing was changed."
fi

if [ "$code" = 2 ]; then
  confirm "This will create $create and change $update resources, and delete none, in:
  $where" || stop "Nothing was changed."
  note "you said yes"
  step "Apply"
  terraform apply -input=false tfplan || stop "The apply stopped halfway. Keep this window open, wait a minute and run the same command again: it continues."
fi
rm -f tfplan

if [ "$local_state" = yes ]; then
  step "Moving the state into the new bucket"
  terraform output -raw backend_tf > backend.tf
  moved=no
  for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    if terraform init -input=false -lockfile=readonly -migrate-state -force-copy > /dev/null; then
      moved=yes
      break
    fi
    echo "Waiting for your access to the bucket to take effect ($attempt of 20)"
    sleep "${RUN_WAIT:-30}"
  done
  [ "$moved" = yes ] || stop "The state could not be moved yet. Keep this window open and run the same command again."
  found=$(terraform state list | wc -l | tr -d ' ')
  [ "$found" -ge "$expected" ] || stop "Only $found of $expected resources arrived in the bucket. The full state is still here, in terraform.tfstate.backup: keep this window open."
  rm -f terraform.tfstate terraform.tfstate.backup
fi

step "Check: nothing left to change"
code=0
terraform plan -input=false -detailed-exitcode > /dev/null || code=$?
case "$code" in
  0)
    echo "ok"
    note "nothing is left to change"
    ;;
  2)
    echo "Terraform still wants to change something. Run the same command again and read the plan."
    note "something is left to change"
    ;;
  *) stop "The check failed. Everything was created: run the same command again." ;;
esac
"${cloud}_last"

step "Check: every subject this cloud trusts"
others=()
for file in $extra; do others+=("../$file"); done
wanted=$(jq -r '.[][]' ../subjects.json ../cost.json ${live:+"../$live"} ${others[@]+"${others[@]}"} | sort)
if diff <(printf '%s\n' "$wanted") <("${cloud}_subjects" | sort); then
  echo "ok   $(printf '%s\n' "$wanted" | wc -l | tr -d ' ') subjects match"
  note "every subject matches"
else
  stop "The list above differs from subjects.json, cost.json${live:+ and $live}${extra:+ and ${extra// / and }} (< expected, > found). Everything was created, but look into this before you use it."
fi

ending=ok
step "For GitHub"
# The one for the costs by itself, every time. It can be typed into GitHub's page where the clipboard does not reach.
cost=$(terraform output -json github_secrets | jq -r '.repos["cloud-labs"].cost // {} | to_entries[] | "\(.key) = \(.value)"')
if [ -n "$cost" ]; then
  printf 'For the settings of cloud-labs, environment cost:\n\n  %s\n\n' "$cost"
fi
if [ "$system" = Darwin ] && [ "$new" = no ]; then
  echo "Nothing new: GitHub has all the ids already."
  exit 0
fi
cat << 'EOF'
Copy everything between the two lines. It holds ids, not passwords, so keep it off public pages.
Then run this on your own computer, in your clone of the repo:

  pbpaste | python3 bootstrap/scripts/load_secrets.py
EOF
echo "--------------------------------------------------"
terraform output -json github_secrets | fold -w 100
echo
echo "--------------------------------------------------"
