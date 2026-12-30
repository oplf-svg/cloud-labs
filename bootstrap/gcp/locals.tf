locals {
  issuer = "https://token.actions.githubusercontent.com"

  # The exact OIDC subjects, one per repo and tier. All three clouds read this file.
  subjects = jsondecode(file("${path.module}/../subjects.json"))

  # What each tier's subject must end with. Anything else stops the plan. GitHub puts the branch at the end because the
  # repos' subject template says so, and a token without it is refused.
  subject_suffix = {
    plan    = "environment:plan:ref:refs/heads/main"
    apply   = "environment:production:ref:refs/heads/main"
    destroy = "environment:nightly-destroy:ref:refs/heads/main"
  }

  # The one identity that reads costs and nothing else. It is not a tier: every tier but plan may write state, and all of
  # them may list its names.
  cost_subject = jsondecode(file("${path.module}/../cost.json"))["cloud-labs"]["cost"]

  # The receiver's deploy, start and stop on Google. Not a tier either: it has rights in showcase-live only.
  live_subject = jsondecode(file("${path.module}/../live-gcp.json"))["cloud-labs"]["live-gcp"]

  # The site's deploy. Not a tier either: it may become site-deploy, and holds nothing else anywhere.
  site_subject = jsondecode(file("${path.module}/../site.json"))["cloud-labs"]["site"]

  identities = merge([
    for repo, tiers in local.subjects : {
      for tier, subject in tiers : "${repo}/${tier}" => {
        repo    = repo
        tier    = tier
        subject = subject
      }
    }
  ]...)

  tier_subjects = {
    for tier in keys(local.subject_suffix) : tier => sort([for id in local.identities : id.subject if id.tier == tier])
  }

  principals = "iam.googleapis.com/${google_iam_workload_identity_pool.github.name}"

  # One exact subject.
  principal = { for key, id in local.identities : key => "principal://${local.principals}/subject/${id.subject}" }

  # The five exact subjects of a tier, see tier_expression in identities.tf.
  tier_principals = { for tier in keys(local.subject_suffix) : tier => "principalSet://${local.principals}/attribute.tier/${tier}" }

  bucket = "tfstate-${random_id.suffix.hex}"
}
