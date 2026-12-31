# Runs against mocked providers: no credentials, nothing is created.

mock_provider "aws" {}

# Each policy has an ARN of its own, so that the tests can tell them apart.
override_resource {
  target = aws_iam_policy.guardrails
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/guardrails" }
}

override_resource {
  target = aws_iam_policy.read_extras
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/read-extras" }
}

override_resource {
  target = aws_iam_policy.workload_boundary
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/workload-boundary" }
}

override_resource {
  target = aws_iam_policy.workload_iam
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/workload-iam" }
}

override_resource {
  target = aws_iam_policy.delete
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/delete" }
}

override_resource {
  target = aws_iam_policy.live_aws_apart
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/live-aws-apart" }
}

override_resource {
  target = aws_iam_policy.site_apart
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/site-apart" }
}

override_resource {
  target = aws_iam_role.site
  values = { arn = "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-site", name = "gha-cloud-labs-site" }
}

override_resource {
  target = aws_sns_topic.live_aws_mail
  values = { arn = "arn:aws:sns:eu-west-2:111122223333:live-aws-mail" }
}

override_resource {
  target = aws_iam_role.live_aws
  values = { arn = "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-live-aws", name = "gha-cloud-labs-live-aws" }
}

override_resource {
  target = aws_iam_policy.arena_boundary
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/arena-boundary" }
}

override_resource {
  target = aws_iam_policy.arena_apart
  values = { arn = "arn:aws:iam::111122223333:policy/github-actions/arena-apart" }
}

override_resource {
  target = aws_sns_topic.arena_mail
  values = { arn = "arn:aws:sns:eu-west-2:111122223333:arena-mail" }
}

override_resource {
  target = aws_iam_role.arena
  values = { arn = "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-arena", name = "gha-cloud-labs-arena" }
}

override_resource {
  target = aws_cloudfront_function.arena
  values = { arn = "arn:aws:cloudfront::111122223333:function/cloud-labs-site-arena-door" }
}

override_resource {
  target = aws_cloudfront_distribution.arena
  values = { arn = "arn:aws:cloudfront::111122223333:distribution/EXAMPLEDOOR" }
}

mock_provider "random" {
  mock_resource "random_id" {
    defaults = { hex = "0a1b2c3d" }
  }
}

variables {
  account_id = "111122223333"

  # Written out again here on purpose, so that a change to subjects.json fails the test.
  repo_ids = {
    webhook-platform   = 1469384538
    k8s-platform-lab   = 1469385215
    ai-ops-agent       = 1469385344
    event-pipeline-lab = 1469385472
    cloud-labs         = 1469385611
  }
  suffixes = {
    plan    = "environment:plan:ref:refs/heads/main"
    apply   = "environment:production:ref:refs/heads/main"
    destroy = "environment:nightly-destroy:ref:refs/heads/main"
  }
  cost_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:cost:ref:refs/heads/main"
}

run "trust" {
  command = apply

  assert {
    condition = { for key, role in aws_iam_role.ci : key => jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] } == merge([
      for repo, id in var.repo_ids : { for tier, suffix in var.suffixes : "${repo}/${tier}" => "repo:oplf-svg@228823995/${repo}@${id}:${suffix}" }
    ]...)
    error_message = "Every role must trust exactly one literal subject, for its own repo and tier."
  }

  assert {
    condition     = length(aws_iam_role.ci) == 15
    error_message = "Five repos with three tiers each make 15 roles."
  }

  assert {
    condition = alltrue([
      for role in aws_iam_role.ci : !strcontains(role.assume_role_policy, "*") && !strcontains(role.assume_role_policy, "StringLike")
    ])
    error_message = "Trust policies must not use wildcards."
  }

  assert {
    condition = alltrue([
      for role in aws_iam_role.ci :
      jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
      && length(jsondecode(role.assume_role_policy).Statement) == 1
      && jsondecode(role.assume_role_policy).Statement[0].Action == "sts:AssumeRoleWithWebIdentity"
    ])
    error_message = "Each trust policy is one web identity statement with the STS audience."
  }

  assert {
    condition = alltrue([
      for role in aws_iam_role.ci :
      jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:ref"] == "refs/heads/main"
    ])
    error_message = "Every role must also require the main branch."
  }

  assert {
    condition = alltrue([
      for role in aws_iam_role.ci :
      can(regex(":environment:(plan|production|nightly-destroy):ref:refs/heads/main$", jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]))
    ])
    error_message = "Only jobs in one of the three environments and on main may be trusted, so never a pull request."
  }
}

run "permissions" {
  command = apply

  assert {
    condition = { for key, a in aws_iam_role_policy_attachment.ci : a.role => a.policy_arn... if endswith(key, "/power-user") } == {
      for repo, id in var.repo_ids : "gha-${repo}-apply" => ["arn:aws:iam::aws:policy/PowerUserAccess"]
    }
    error_message = "Only the apply roles may have PowerUserAccess."
  }

  assert {
    condition = { for role in distinct([for a in aws_iam_role_policy_attachment.ci : a.role]) : role => toset([for a in aws_iam_role_policy_attachment.ci : a.policy_arn if a.role == role]) } == merge([
      for repo, id in var.repo_ids : {
        "gha-${repo}-plan" = toset([
          "arn:aws:iam::aws:policy/SecurityAudit",
          "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess",
          "arn:aws:iam::111122223333:policy/github-actions/read-extras",
          "arn:aws:iam::111122223333:policy/github-actions/guardrails",
        ])
        "gha-${repo}-apply" = toset([
          "arn:aws:iam::aws:policy/PowerUserAccess",
          "arn:aws:iam::111122223333:policy/github-actions/workload-iam",
          "arn:aws:iam::111122223333:policy/github-actions/guardrails",
        ])
        "gha-${repo}-destroy" = toset([
          "arn:aws:iam::aws:policy/SecurityAudit",
          "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess",
          "arn:aws:iam::111122223333:policy/github-actions/read-extras",
          "arn:aws:iam::111122223333:policy/github-actions/delete",
          "arn:aws:iam::111122223333:policy/github-actions/guardrails",
        ])
      }
    ]...)
    error_message = "Every role must carry the guardrails and the policies of its own tier, and no others."
  }

  assert {
    condition     = alltrue([for s in jsondecode(aws_iam_policy.guardrails.policy).Statement : s.Effect == "Deny"])
    error_message = "The guardrails policy may only deny."
  }

  assert {
    condition = alltrue(flatten([
      for s in jsondecode(aws_iam_policy.delete.policy).Statement : [
        for a in flatten([s.Action]) : can(regex("^[a-z0-9-]+:(BatchDelete|CancelSpot|DELETE$|Delete|Deregister|Detach|Disassociate|Release|Remove|RetireGrant$|Revoke|ScheduleKeyDeletion$|Stop|Terminate|Unsubscribe$)", a))
        || a == "route53:ChangeResourceRecordSets"
      ]
    ]))
    error_message = "The destroy roles may only be given actions that remove things."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_policy.read_extras.policy).Statement : alltrue([
        for a in s.Action : can(regex("^[a-z0-9-]+:(BatchGet|Describe|Get|List|Validate)", a))
      ]) if s.Effect == "Allow"
    ])
    error_message = "Read extras may only read."
  }

  assert {
    condition = [
      for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s.Condition.StringEquals["aws:FederatedProvider"]
      if s.Effect == "Deny" && s.Action == "*" && s.Resource == "*"
    ] == ["arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com"]
    error_message = "A workload role must be useless to anyone who comes in through GitHub."
  }

  assert {
    condition = alltrue([
      for sid in ["NoAccountBillingOrPersonalData", "NoPurchasesOrCommitments", "NoOtherSignIn", "NoRoleChaining"] :
      contains([for s in jsondecode(aws_iam_policy.guardrails.policy).Statement : s.Sid if s.Effect == "Deny"], sid)
      ]) && alltrue([
      # The boundary has the same statements without their names, for the room.
      for s in jsondecode(aws_iam_policy.guardrails.policy).Statement :
      contains([for b in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : jsonencode(b)], jsonencode({ for key, value in s : key => value if key != "Sid" }))
      if contains(["NoAccountBillingOrPersonalData", "NoPurchasesOrCommitments", "NoOtherSignIn"], s.Sid)
      ]) && contains(jsondecode(aws_iam_policy.workload_boundary.policy).Statement, {
      Effect      = "Deny"
      Action      = ["sts:AssumeRole", "sts:AssumeRoot"]
      NotResource = "arn:aws:iam::111122223333:role/workload/*"
    })
    error_message = "Pipelines and the workloads they create share the same denies."
  }

  # Everything that can change a flat-rate plan, from AWS's own list of actions.
  assert {
    condition = alltrue([
      for p in [aws_iam_policy.guardrails, aws_iam_policy.workload_boundary] : alltrue([
        for a in ["ApprovePaidSubscription", "AssociateResourcesToSubscription", "CancelSubscription", "CancelSubscriptionChange", "CreateSubscription", "DisassociateResourcesFromSubscription", "UpdateSubscription"] :
        anytrue([
          for s in jsondecode(p.policy).Statement : anytrue([for d in flatten([s.Action]) : can(regex("^${replace(d, "*", ".*")}$", "pricingplanmanager:${a}"))])
          if s.Effect == "Deny" && try(s.Resource, "") == "*" && can(s.Action) && !can(s.Condition)
        ])
      ])
    ])
    error_message = "No pipeline, and nothing that one creates, may change a flat-rate plan."
  }

  # Accepting terms is a person's own decision, for models as for anything that is sold on Marketplace.
  assert {
    condition = alltrue([
      for p in [aws_iam_policy.guardrails, aws_iam_policy.workload_boundary] : alltrue([
        for a in ["aws-marketplace:AcceptAgreementRequest", "aws-marketplace:CreateAgreementRequest", "aws-marketplace:Subscribe", "bedrock:CreateFoundationModelAgreement", "bedrock:PutFoundationModelEntitlement", "bedrock:PutUseCaseForModelAccess"] :
        anytrue([
          for s in jsondecode(p.policy).Statement : anytrue([for d in flatten([s.Action]) : can(regex("^${replace(d, "*", ".*")}$", a))])
          if s.Effect == "Deny" && try(s.Resource, "") == "*" && can(s.Action) && !can(s.Condition)
        ])
      ])
    ])
    error_message = "No pipeline, and nothing that one creates, may accept the terms of a model or of Marketplace."
  }

  # What the look at the site needs, and the AWS policies leave out.
  assert {
    condition = alltrue([
      for a in ["cloudfront:DescribeFunction", "pricingplanmanager:ListSubscriptions", "s3:ListTagsForResource"] :
      contains(flatten([for s in jsondecode(aws_iam_policy.read_extras.policy).Statement : s.Action if s.Effect == "Allow"]), a)
    ])
    error_message = "Plan must be able to look at a site on CloudFront."
  }

  # What Terraform reads of Cloud Map, also while it deletes there, and what a night asks to see that nothing is left.
  assert {
    condition = alltrue([
      for a in ["GetNamespace", "GetOperation", "GetService", "ListInstances", "ListNamespaces", "ListServices", "ListTagsForResource"] :
      contains(flatten([for s in jsondecode(aws_iam_policy.read_extras.policy).Statement : s.Action if s.Effect == "Allow"]), "servicediscovery:${a}")
    ])
    error_message = "Plan and destroy must be able to read the way from an API Gateway to containers."
  }

  assert {
    condition = alltrue([
      for p in [aws_iam_policy.guardrails, aws_iam_policy.read_extras, aws_iam_policy.workload_boundary, aws_iam_policy.workload_iam, aws_iam_policy.delete] : length(p.policy) <= 6144
    ])
    error_message = "A managed policy must stay within 6,144 characters."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_policy.workload_iam.policy).Statement :
      s.Condition.StringEquals["iam:PermissionsBoundary"] == "arn:aws:iam::111122223333:policy/github-actions/workload-boundary" if s.Sid == "GrantOnlyUnderBoundary"
    ])
    error_message = "Workload roles must be created under the boundary."
  }
}

run "models" {
  command = apply

  # The form of an entry. A name with a wildcard in it would be more than one model.
  assert {
    condition = alltrue([
      for name, m in local.models :
      can(regex("^[a-z0-9-]+$", name))
      && jsonencode(keys(m)) == jsonencode(["aws"])
      && jsonencode(keys(m.aws)) == jsonencode(["model", "profile", "regions"])
      && can(regex("^[a-z0-9]+[.][a-z0-9.:-]+$", m.aws.model))
      && (
        m.aws.profile == null ? jsonencode(m.aws.regions) == jsonencode(["eu-west-2"])
        : m.aws.profile == "eu.${m.aws.model}" ? jsonencode(m.aws.regions) == jsonencode(["eu-*"])
        : m.aws.profile == "global.${m.aws.model}" && jsonencode(m.aws.regions) == jsonencode(["eu-west-2", ""])
      )
    ])
    error_message = "A model in models.json is one model, in London, in Europe or worldwide."
  }

  # Written out again here on purpose, so that a change to models.json fails the test.
  assert {
    condition = jsonencode([for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s if try(s.Sid, "") == "OnlyListedModels"]) == jsonencode([{
      Sid    = "OnlyListedModels"
      Effect = "Deny"
      Action = "bedrock:Invoke*"
      NotResource = [
        "arn:aws:bedrock:eu-west-2:111122223333:inference-profile/eu.anthropic.claude-haiku-5-5",
        "arn:aws:bedrock:eu-*::foundation-model/anthropic.claude-haiku-5-5",
        "arn:aws:bedrock:eu-west-2:111122223333:project/*",
      ]
    }])
    error_message = "A workload may call the one model in the list, through its European profile, and no other."
  }

  # From AWS's own list of actions: what runs, trains or hosts a model, or signs in with a key.
  assert {
    condition = alltrue([
      for p in [aws_iam_policy.guardrails, aws_iam_policy.workload_boundary] : alltrue([
        for a in [
          "bedrock-mantle:CallWithBearerToken", "bedrock-mantle:CreateCustomizedModel", "bedrock-mantle:CreateFineTuningJob", "bedrock-mantle:CreateInference", "bedrock-mantle:CreateReservation", "bedrock-mantle:UpdateReservation",
          "bedrock:AgenticRetrieveStream", "bedrock:CallWithBearerToken", "bedrock:CreateAdvancedPromptOptimizationJob", "bedrock:CreateCustomModel", "bedrock:CreateCustomModelDeployment", "bedrock:CreateEvaluationJob",
          "bedrock:CreateInferenceProfile", "bedrock:CreateMarketplaceModelEndpoint", "bedrock:CreateModelCopyJob", "bedrock:CreateModelCustomizationJob", "bedrock:CreateModelEvaluationJob", "bedrock:CreateModelImportJob",
          "bedrock:CreateModelInvocationJob", "bedrock:CreatePromptRouter", "bedrock:CreateProvisionedModelThroughput", "bedrock:GenerateQuery", "bedrock:IngestKnowledgeBaseDocuments", "bedrock:OptimizePrompt",
          "bedrock:RegisterMarketplaceModelEndpoint", "bedrock:Rerank", "bedrock:Retrieve", "bedrock:RetrieveAndGenerate", "bedrock:StartAutomatedReasoningPolicyBuildWorkflow", "bedrock:StartAutomatedReasoningPolicyTestWorkflow",
          "bedrock:StartFlowExecution", "bedrock:StartIngestionJob", "bedrock:UpdateCustomModelDeployment", "bedrock:UpdateMarketplaceModelEndpoint", "bedrock:UpdateProvisionedModelThroughput",
        ] :
        anytrue([
          for s in jsondecode(p.policy).Statement : anytrue([for d in flatten([s.Action]) : can(regex("^${replace(d, "*", ".*")}$", a))])
          if s.Effect == "Deny" && try(s.Resource, "") == "*" && can(s.Action) && !can(s.Condition)
        ])
      ])
    ])
    error_message = "No pipeline, and nothing that one creates, may use models in another way than by calling a listed one."
  }

  assert {
    condition = alltrue([
      for a in ["InvokeAgent", "InvokeBuilder", "InvokeDataAutomationAsync", "InvokeFlow", "InvokeInlineAgent", "InvokeModel", "InvokeModelWithResponseStream", "InvokeTool"] :
      anytrue([
        for s in jsondecode(aws_iam_policy.guardrails.policy).Statement : anytrue([for d in flatten([s.Action]) : can(regex("^${replace(d, "*", ".*")}$", "bedrock:${a}"))])
        if s.Effect == "Deny" && try(s.Resource, "") == "*" && can(s.Action) && !can(s.Condition)
      ])
    ])
    error_message = "No pipeline may call a model itself."
  }

  # Otherwise the list would be worth nothing: a workload could call no model at all.
  assert {
    condition = alltrue([
      for a in ["InvokeModel", "InvokeModelWithResponseStream"] : !anytrue([
        for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : anytrue([for d in flatten([s.Action]) : can(regex("^${replace(d, "*", ".*")}$", "bedrock:${a}"))])
        if s.Effect == "Deny" && try(s.Resource, "") == "*" && can(s.Action) && !can(s.Condition)
      ])
    ])
    error_message = "A workload must be able to call a listed model."
  }
}

run "cost" {
  command = apply

  assert {
    condition = jsondecode(aws_iam_role.cost.assume_role_policy) == {
      Version = "2012-10-17"
      Statement = [{
        Effect    = "Allow"
        Principal = { Federated = "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com" }
        Action    = "sts:AssumeRoleWithWebIdentity"
        Condition = { StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = var.cost_subject
          "token.actions.githubusercontent.com:ref" = "refs/heads/main"
        } }
      }]
    }
    error_message = "The cost role must trust one literal subject, of cloud-labs, in an environment of its own, on main."
  }

  assert {
    condition     = aws_iam_role.cost.name == "gha-cloud-labs-cost" && aws_iam_role.cost.path == "/github-actions/" && aws_iam_role.cost.max_session_duration == 3600
    error_message = "The cost role must lie where the other roles are protected, and end after an hour."
  }

  assert {
    condition = jsondecode(aws_iam_role_policy.cost.policy) == {
      Version = "2012-10-17"
      Statement = [
        { Sid = "ReadCosts", Effect = "Allow", Action = ["ce:GetCostAndUsage"], Resource = "*" },
        { Sid = "NothingElse", Effect = "Deny", NotAction = ["ce:GetCostAndUsage"], Resource = "*" },
      ]
    }
    error_message = "The cost role may ask for costs, and everything else is denied."
  }

  assert {
    condition = (
      aws_iam_role_policy.cost.role == "gha-cloud-labs-cost"
      && !contains([for a in aws_iam_role_policy_attachment.ci : a.role], "gha-cloud-labs-cost")
      && !contains([for p in aws_iam_role_policy.state : p.role], "gha-cloud-labs-cost")
      && !contains(keys(aws_iam_role.ci), "cloud-labs/cost")
    )
    error_message = "The cost role must be no tier: no managed policy and no right to any state."
  }

  # The list that every tier's rights are made from must not know it.
  assert {
    condition     = length(local.identities) == 15 && toset([for id in local.identities : id.tier]) == toset(["plan", "apply", "destroy"])
    error_message = "subjects.json has three tiers. The cost identity stands in cost.json."
  }

  assert {
    condition     = jsondecode(file("../cost.json")) == { cloud-labs = { cost = var.cost_subject } } && contains(output.trusted_subjects, var.cost_subject) && length(output.trusted_subjects) == 22
    error_message = "cost.json holds one subject, and the account trusts that one, the live feed's, the domain's, the undo's, the repair's, the arena's and the 15."
  }
}

run "state" {
  command = apply

  assert {
    condition = alltrue([
      for key, p in aws_iam_role_policy.state :
      toset(flatten([for s in jsondecode(p.policy).Statement : s.Action])) == toset(
        endswith(key, "/plan") ? ["s3:ListBucket", "s3:GetObject"] : ["s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      )
    ])
    error_message = "Plan roles may only read state."
  }

  assert {
    condition = alltrue([
      for key, p in aws_iam_role_policy.state : alltrue([
        for s in jsondecode(p.policy).Statement :
        s.Sid == "FindState" ? s.Resource == "arn:aws:s3:::tfstate-0a1b2c3d" : startswith(s.Resource, "arn:aws:s3:::tfstate-0a1b2c3d/${split("/", key)[0]}/")
      ])
    ])
    error_message = "A role may only reach its own repo's state."
  }

  assert {
    condition = (
      aws_s3_bucket_public_access_block.state.block_public_acls
      && aws_s3_bucket_public_access_block.state.block_public_policy
      && aws_s3_bucket_public_access_block.state.ignore_public_acls
      && aws_s3_bucket_public_access_block.state.restrict_public_buckets
    )
    error_message = "All four public access blocks must be on."
  }

  assert {
    condition     = aws_s3_bucket_versioning.state.versioning_configuration[0].status == "Enabled"
    error_message = "Versioning must be on."
  }

  assert {
    condition     = one(aws_s3_bucket_server_side_encryption_configuration.state.rule).apply_server_side_encryption_by_default[0].sse_algorithm == "AES256"
    error_message = "Encryption at rest must be on."
  }

  assert {
    condition = (
      alltrue([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s.Effect == "Deny"])
      && length([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if startswith(s.Sid, "OnlyOwnState")]) == 9
    )
    error_message = "The bucket policy may only deny, and must isolate each repo."
  }
}

run "github_secrets" {
  command = apply

  assert {
    condition = output.github_secrets == {
      cloud = "aws"
      repos = {
        for repo, id in var.repo_ids : repo => merge({
          repository = {
            AWS_ACCOUNT_ID            = "111122223333"
            AWS_ROLE_ARN              = aws_iam_role.ci["${repo}/plan"].arn
            AWS_STATE_BUCKET          = "tfstate-0a1b2c3d"
            AWS_WORKLOAD_BOUNDARY_ARN = aws_iam_policy.workload_boundary.arn
          }
          production      = { AWS_ROLE_ARN = aws_iam_role.ci["${repo}/apply"].arn }
          nightly-destroy = { AWS_ROLE_ARN = aws_iam_role.ci["${repo}/destroy"].arn }
        }, repo == "cloud-labs" ? { cost = { AWS_ROLE_ARN = aws_iam_role.cost.arn }, live-aws = { AWS_ROLE_ARN = aws_iam_role.live_aws.arn }, dns = { AWS_ROLE_ARN = aws_iam_role.dns.arn }, undo = { AWS_ROLE_ARN = aws_iam_role.undo.arn }, think = { AWS_ROLE_ARN = aws_iam_role.think.arn }, arena = { AWS_ROLE_ARN = aws_iam_role.arena.arn }, site = { AWS_ROLE_ARN = aws_iam_role.site.arn } } : {})
      }
    }
    error_message = "Each environment must get its own role, other jobs the plan role, and only cloud-labs the cost, live-aws, dns, undo, think, arena and site roles."
  }

  assert {
    condition     = length(distinct(concat([for role in aws_iam_role.ci : role.arn], [aws_iam_role.cost.arn, aws_iam_role.live_aws.arn, aws_iam_role.dns.arn, aws_iam_role.undo.arn, aws_iam_role.think.arn, aws_iam_role.arena.arn, aws_iam_role.site.arn]))) == 22
    error_message = "The comparison above needs 22 different roles."
  }
}

run "live_aws" {
  command = apply

  variables {
    live_aws_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:live-aws:ref:refs/heads/main"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.live_aws.assume_role_policy).Statement[0].Condition.StringEquals == {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = var.live_aws_subject
        "token.actions.githubusercontent.com:ref" = "refs/heads/main"
      }
      && aws_iam_role.live_aws.path == "/github-actions/"
      && contains(output.trusted_subjects, var.live_aws_subject)
    )
    error_message = "The live feed's role trusts one literal subject, of cloud-labs, in the environment live-aws, on main."
  }

  assert {
    condition = (
      alltrue([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s.Effect == "Allow" && !contains(flatten([s.Resource]), "*") if s.Sid != "ReadsOfNoResource"])
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s if s.Sid == "ReadsOfNoResource"]).Action == ["cloudwatch:GetMetricStatistics", "lambda:ListEventSourceMappings", "logs:DescribeLogGroups"]
      && alltrue([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : alltrue([for r in flatten([s.Resource]) : strcontains(r, "live") || r == "*" || r == "arn:aws:s3:::tfstate-0a1b2c3d"])])
    )
    error_message = "The live feed's role may act on its own resources by name, and nowhere else."
  }

  # Its roles are the bootstrap's: it may hand them over, and change nothing of any role.
  assert {
    condition = (
      flatten([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : [for a in flatten([s.Action]) : a if startswith(a, "iam:")]]) == ["iam:PassRole"]
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s.Resource if contains(flatten([s.Action]), "iam:PassRole")]) == [
        "arn:aws:iam::111122223333:role/workload/live-receiver", "arn:aws:iam::111122223333:role/workload/live-start-stop", "arn:aws:iam::111122223333:role/workload/live-stop",
      ]
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s if s.Sid == "ArmTheStopAgain"]).Action == ["cloudwatch:SetAlarmState"]
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s if s.Sid == "ArmTheStopAgain"]).Resource == ["arn:aws:cloudwatch:eu-west-2:111122223333:alarm:live-requests-*"]
    )
    error_message = "The live feed's role may pass its three roles to their services and arm its stop again; it may make, change or delete no role and no right."
  }

  # It publishes versions and moves the pointer between them, and cannot end the pointer.
  assert {
    condition = (
      [for a in one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s.Action if s.Sid == "TheFunction"]) : a if can(regex("Alias|Version", a))] == ["lambda:CreateAlias", "lambda:PublishVersion", "lambda:UpdateAlias"]
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s.Resource if s.Sid == "TheFunction"]) == ["arn:aws:lambda:eu-west-2:111122223333:function:live-receiver", "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver:*"]
    )
    error_message = "The live feed's role may publish versions of its function and move its pointer, not delete the pointer."
  }

  # Not a call of the function, no grant of it to an account or a role, and alarms that only mail.
  assert {
    condition = (
      !anytrue([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : anytrue([for x in flatten([s.Action]) : contains(["lambda:*", "lambda:Invoke*", "lambda:InvokeFunction", "lambda:AddPermission", "lambda:*Permission"], x)]) if s.Sid != "OnlyItsPublicAddress"])
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s if s.Sid == "OnlyItsPublicAddress"]).Action == ["lambda:AddPermission"]
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s if s.Sid == "OnlyItsPublicAddress"]).Condition.StringEquals == { "lambda:Principal" = "*" }
      && !anytrue([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : contains(flatten([s.Action]), "cloudwatch:PutMetricAlarm") if s.Sid != "AlarmsThatOnlyMail"])
      && one([for s in jsondecode(aws_iam_role_policy.live_aws.policy).Statement : s if s.Sid == "AlarmsThatOnlyMail"]).Condition == {
        "ForAllValues:StringEquals" = { "cloudwatch:AlarmActions" = ["arn:aws:sns:eu-west-2:111122223333:live-aws-mail"] }
        Null                        = { "cloudwatch:AlarmActions" = "false" }
      }
    )
    error_message = "The live feed's role may not call the function, grant it to anyone but the public address, or make an alarm that does more than mail."
  }

  assert {
    condition = (
      one([for s in jsondecode(aws_sns_topic_policy.live_aws_mail.policy).Statement : s if s.Sid == "TheStopsFailureMayTell"]).Principal == { Service = "events.amazonaws.com" }
      && one([for s in jsondecode(aws_sns_topic_policy.live_aws_mail.policy).Statement : s if s.Sid == "TheStopsFailureMayTell"]).Condition == { ArnEquals = { "aws:SourceArn" = "arn:aws:events:eu-west-2:111122223333:rule/live-stop-failed" } }
    )
    error_message = "Only the rule that notices a failed stop may mail through the topic, of EventBridge's rules."
  }

  assert {
    condition = (
      { for k, r in aws_iam_role.live_receiver : k => [r.name, r.path, r.permissions_boundary, jsondecode(r.assume_role_policy).Statement[0].Principal.Service] } == {
        function   = ["live-receiver", "/workload/", "arn:aws:iam::111122223333:policy/github-actions/workload-boundary", "lambda.amazonaws.com"]
        stop       = ["live-stop", "/workload/", "arn:aws:iam::111122223333:policy/github-actions/workload-boundary", "ssm.amazonaws.com"]
        start_stop = ["live-start-stop", "/workload/", "arn:aws:iam::111122223333:policy/github-actions/workload-boundary", "events.amazonaws.com"]
      }
      && alltrue([for k, r in aws_iam_role.live_receiver : jsondecode(r.assume_role_policy).Statement[0].Condition == { StringEquals = { "aws:SourceAccount" = "111122223333" } } if k != "function"])
      && !can(jsondecode(aws_iam_role.live_receiver["function"].assume_role_policy).Statement[0].Condition)
    )
    error_message = "The receiver's three roles: one service each, of this account only, under the workload boundary."
  }

  assert {
    condition = (
      jsonencode({ for s in jsondecode(aws_iam_role_policy.live_receiver["function"].policy).Statement : s.Sid => [sort(s.Action), s.Resource] }) == jsonencode({
        ItsTable      = [["dynamodb:ConditionCheckItem", "dynamodb:PutItem", "dynamodb:TransactWriteItems", "dynamodb:UpdateItem"], "arn:aws:dynamodb:eu-west-2:111122223333:table/live"]
        ItsIndex      = [["dynamodb:Query"], "arn:aws:dynamodb:eu-west-2:111122223333:table/live/index/newest"]
        ItsSecret     = [["ssm:GetParameter"], "arn:aws:ssm:eu-west-2:111122223333:parameter/live-receiver/github-secret"]
        OpenItsSecret = [["kms:Decrypt"], "arn:aws:kms:eu-west-2:111122223333:key/*"]
        ItsLogs       = [["logs:CreateLogStream", "logs:PutLogEvents"], "arn:aws:logs:eu-west-2:111122223333:log-group:/aws/lambda/live-receiver:*"]
      })
      && one([for s in jsondecode(aws_iam_role_policy.live_receiver["function"].policy).Statement : s.Condition if s.Sid == "OpenItsSecret"]).StringEquals == {
        "kms:ViaService"                      = "ssm.eu-west-2.amazonaws.com"
        "kms:EncryptionContext:PARAMETER_ARN" = "arn:aws:ssm:eu-west-2:111122223333:parameter/live-receiver/github-secret"
      }
      && jsondecode(aws_iam_role_policy.live_receiver["stop"].policy).Statement == [{ Sid = "OnlyItsConcurrency", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency"], Resource = "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver" }]
      && length(jsondecode(aws_iam_role_policy.live_receiver["start_stop"].policy).Statement) == 2
      && one([for s in jsondecode(aws_iam_role_policy.live_receiver["start_stop"].policy).Statement : s.Resource if s.Sid == "StartTheRunbook"]) == ["arn:aws:ssm:eu-west-2:111122223333:automation-definition/live-stop:*", "arn:aws:ssm:eu-west-2:111122223333:document/live-stop", "arn:aws:ssm:eu-west-2:111122223333:automation-execution/*"]
      && one([for s in jsondecode(aws_iam_role_policy.live_receiver["start_stop"].policy).Statement : s.Resource if s.Sid == "HandItItsRole"]) == "arn:aws:iam::111122223333:role/workload/live-stop"
    )
    error_message = "The function may use its table, its index, its one secret and its logs; the stop its concurrency; EventBridge start the stop. Nothing else."
  }

  assert {
    condition = (
      toset([for a in aws_iam_role_policy_attachment.live_aws_apart : a.role]) == toset([for r in aws_iam_role.ci : r.name])
      && length(aws_iam_role_policy_attachment.live_aws_apart) == 15
      && alltrue([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s.Effect == "Deny"])
      && contains(one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s.Resource if s.Sid == "OnlyLookAtTheReceiver"]), "arn:aws:dynamodb:eu-west-2:111122223333:table/live")
      && alltrue([for a in ["dynamodb:DeleteTable", "dynamodb:GetItem", "dynamodb:Query", "dynamodb:BatchGetItem", "dynamodb:PartiQLSelect", "ssm:GetParameter", "ssm:GetParameters", "ssm:GetParameterHistory", "lambda:InvokeFunction", "lambda:UpdateFunctionCode", "lambda:PublishVersion", "lambda:CreateAlias", "lambda:UpdateAlias", "lambda:DeleteAlias", "iam:PutRolePolicy", "iam:UpdateAssumeRolePolicy", "logs:GetLogEvents", "logs:FilterLogEvents", "cloudwatch:SetAlarmState"] :
        !anytrue([for d in one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s.NotAction if s.Sid == "OnlyLookAtTheReceiver"]) : can(regex("^${replace(d, "*", ".*")}$", a))])
      ])
      && one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s if s.Sid == "NoReachAround"]) == { Sid = "NoReachAround", Effect = "Deny", Action = ["events:UpdateEventBus", "ssm:GetParametersByPath"], Resource = ["arn:aws:events:eu-west-2:111122223333:event-bus/default", "arn:aws:ssm:eu-west-2:111122223333:parameter/", "arn:aws:ssm:eu-west-2:111122223333:parameter/live-receiver"] }
      && one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s if s.Sid == "NoAccountWideLogs"]) == { Sid = "NoAccountWideLogs", Effect = "Deny", Action = ["logs:DeleteAccountPolicy", "logs:PutAccountPolicy", "ssm:SendA*", "ssm:Stop*"], Resource = "*" }
      && one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s if s.Sid == "NoMappingToIt"]) == {
        Sid       = "NoMappingToIt"
        Effect    = "Deny"
        Action    = ["lambda:CreateEventSourceMapping", "lambda:UpdateEventSourceMapping"]
        Resource  = "*"
        Condition = { StringLike = { "lambda:FunctionArn" = ["*function:live-receiver*", "live-receiver*"] } }
      }
    )
    error_message = "Every other role of the pipelines, the night's too, may only look at the receiver: never delete it, call it, read its items or its secret, also not by path."
  }

  # The one read of its items: a Scan of the table, for cloud-labs' plan role alone, to check seen == stored before each deploy.
  assert {
    condition = (
      one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s if s.Sid == "OnlyThePlanCountsItsItems"]) == {
        Sid       = "OnlyThePlanCountsItsItems"
        Effect    = "Deny"
        Action    = "dynamodb:Scan"
        Resource  = ["arn:aws:dynamodb:eu-west-2:111122223333:table/live", "arn:aws:dynamodb:eu-west-2:111122223333:table/live/*"]
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-plan" } }
      }
      # The first deny leaves Scan, and only Scan, to the second.
      && [for d in one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s.NotAction if s.Sid == "OnlyLookAtTheReceiver"]) : d if startswith(d, "dynamodb:")] == ["dynamodb:Describe*", "dynamodb:GetResourcePolicy", "dynamodb:List*", "dynamodb:Scan"]
      && one([for s in jsondecode(aws_iam_role_policy.live_aws_look.policy).Statement : s if s.Sid == "CountItsItems"]) == { Sid = "CountItsItems", Effect = "Allow", Action = ["dynamodb:Scan"], Resource = "arn:aws:dynamodb:eu-west-2:111122223333:table/live" }
      && aws_iam_role_policy.live_aws_look.role == aws_iam_role.ci["cloud-labs/plan"].name
      && length([for s in jsondecode(aws_iam_role_policy.live_aws_look.policy).Statement : s if s.Effect == "Allow" && anytrue([for a in flatten([s.Action]) : can(regex("^dynamodb:(GetItem|BatchGetItem|Query|PartiQL|GetRecords|\\*)", a))])]) == 0
    )
    error_message = "Of the receiver's items, only cloud-labs' plan role may read anything, and only by a Scan of the table."
  }

  # Where the stop's mails go: only cloud-labs' plan role may list the subscriptions, and only of the topic live-aws-mail, so that
  # every look can count them.
  assert {
    condition = (
      one([for s in jsondecode(aws_iam_role_policy.live_aws_look.policy).Statement : s if s.Sid == "CountWhoHearsTheMails"]) == {
        Sid = "CountWhoHearsTheMails", Effect = "Allow", Action = ["sns:ListSubscriptionsByTopic"], Resource = "arn:aws:sns:eu-west-2:111122223333:live-aws-mail"
      }
      && one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s if s.Sid == "OnlyThePlanCountsWhoHearsTheMails"]) == {
        Sid       = "OnlyThePlanCountsWhoHearsTheMails"
        Effect    = "Deny"
        Action    = "sns:ListSubscriptionsByTopic"
        Resource  = ["arn:aws:sns:eu-west-2:111122223333:live-*"]
        Condition = { ArnNotEquals = { "aws:PrincipalArn" = "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-plan" } }
      }
      # The first deny leaves this one list of SNS, and nothing else that could change or reach the topic, to the second.
      && [for d in one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s.NotAction if s.Sid == "OnlyLookAtTheReceiver"]) : d if startswith(d, "sns:")] == ["sns:GetTopicAttributes", "sns:ListTagsForResource", "sns:ListSubscriptionsByTopic"]
      # No other right on SNS for the plan role.
      && length([for s in jsondecode(aws_iam_role_policy.live_aws_look.policy).Statement : s if s.Effect == "Allow" && s.Sid != "LookAtTheReceiver" && anytrue([for a in flatten([s.Action]) : startswith(a, "sns:")])]) == 1
    )
    error_message = "Only cloud-labs' plan role may list who gets the stop's mails, only on live-aws-mail, and nothing more on SNS."
  }

  # Else an apply role could make a workload role of another name, with rights on the receiver.
  assert {
    condition = (
      one([for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s if can(s.Condition.ArnNotLike) && try(s.Action, "") == "*"]) == {
        Effect = "Deny"
        Action = "*"
        Resource = [
          "arn:aws:events:*:*:*/live-*", "arn:aws:logs:*:*:*/live-*", "arn:aws:ssm:*:*:*/live-*",
          "arn:aws:cloudwatch:*:*:*:live-*", "arn:aws:lambda:*:*:*:live-*", "arn:aws:sns:*:*:live-*",
          "arn:aws:dynamodb:eu-west-2:*:table/live", "arn:aws:dynamodb:eu-west-2:*:table/live/*",
          "arn:aws:iam::*:role/workload/live-*",
        ]
        Condition = { ArnNotLike = { "aws:PrincipalArn" = ["arn:aws:iam::111122223333:role/workload/live-receiver", "arn:aws:iam::111122223333:role/workload/live-start-stop", "arn:aws:iam::111122223333:role/workload/live-stop"] } }
      }
      && contains(jsondecode(aws_iam_policy.workload_boundary.policy).Statement, { Effect = "Deny", Action = "events:UpdateEventBus", Resource = "arn:aws:events:eu-west-2:111122223333:event-bus/default" })
      && contains(jsondecode(aws_iam_policy.workload_boundary.policy).Statement, { Effect = "Deny", Action = ["logs:DeleteAccountPolicy", "logs:PutAccountPolicy", "ssm:SendA*", "ssm:Stop*"], Resource = "*" })
      && contains(jsondecode(aws_iam_policy.workload_boundary.policy).Statement, {
        Effect    = "Deny"
        Action    = ["lambda:CreateEventSourceMapping", "lambda:UpdateEventSourceMapping"]
        Resource  = "*"
        Condition = { StringLike = { "lambda:FunctionArn" = ["*function:live-receiver*", "live-receiver*"] } }
      })
      # Only the function's role may open the secret, whichever call reaches it: in the boundary and for the 15.
      && contains(jsondecode(aws_iam_policy.workload_boundary.policy).Statement, {
        Effect   = "Deny"
        Action   = "kms:Decrypt"
        Resource = "*"
        Condition = {
          StringLike = { "kms:EncryptionContext:PARAMETER_ARN" = ["*:parameter/live-receiver/*", "*:parameter/arena/*"] }
          ArnNotLike = { "aws:PrincipalArn" = "arn:aws:iam::111122223333:role/workload/live-receiver" }
        }
      })
      && contains(jsondecode(aws_iam_policy.live_aws_apart.policy).Statement, merge({
        Effect   = "Deny"
        Action   = "kms:Decrypt"
        Resource = "*"
        Condition = {
          StringLike = { "kms:EncryptionContext:PARAMETER_ARN" = "*:parameter/live-receiver/*" }
          ArnNotLike = { "aws:PrincipalArn" = "arn:aws:iam::111122223333:role/workload/live-receiver" }
        }
      }, { Sid = "NoOpeningTheSecret" }))
      && one([for s in jsondecode(aws_iam_role_policy.live_receiver["function"].policy).Statement : s.Condition.StringEquals["kms:EncryptionContext:PARAMETER_ARN"] if s.Sid == "OpenItsSecret"]) == "arn:aws:ssm:eu-west-2:111122223333:parameter/live-receiver/github-secret"
    )
    error_message = "Every role that a pipeline makes carries the same deny, except the receiver's own three, and only the function's role may open the secret."
  }

  # IAM refuses an ARN whose service holds a wildcard ("Resource vendor must be fully qualified and cannot contain regexes"), and
  # the refusal comes only at the apply, after other parts are made. Every ARN in every policy here names its service.
  assert {
    condition = alltrue(flatten([
      for policy in concat(
        [for p in [aws_iam_policy.workload_boundary, aws_iam_policy.live_aws_apart, aws_iam_policy.site_apart, aws_iam_policy.guardrails, aws_iam_policy.workload_iam, aws_iam_policy.delete, aws_iam_policy.read_extras] : p.policy],
        [aws_iam_role_policy.live_aws.policy, aws_iam_role_policy.live_aws_look.policy, aws_s3_bucket_policy.state.policy, aws_sns_topic_policy.live_aws_mail.policy],
        [for p in aws_iam_role_policy.live_receiver : p.policy],
        ) : [
        for s in jsondecode(policy).Statement : [
          for r in flatten([try(s.Resource, []), try(s.NotResource, [])]) : !startswith(r, "arn:") || can(regex("^arn:aws:[a-z0-9-]+:[^:]*:[^:]*:", r))
        ]
      ]
    ]))
    error_message = "An ARN in a policy has no fully named service, which IAM refuses."
  }

  # The boundary names the receiver by pattern: every one of its resources has to match one.
  assert {
    condition = alltrue([
      for arn in one([for s in jsondecode(aws_iam_policy.live_aws_apart.policy).Statement : s.Resource if s.Sid == "OnlyLookAtTheReceiver"]) :
      anytrue([for pattern in one([for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s.Resource if can(s.Condition.ArnNotLike) && try(s.Action, "") == "*"]) : can(regex("^${replace(replace(pattern, ".", "\\."), "*", ".*")}$", arn))])
    ])
    error_message = "A resource of the receiver is not in the boundary's deny."
  }

  # And nothing else: other stacks keep names such as these.
  assert {
    condition = !anytrue(flatten([
      for arn in [
        "arn:aws:dynamodb:eu-west-2:111122223333:table/livestock", "arn:aws:logs:eu-west-2:111122223333:log-group:/aws/lambda/liveness",
        "arn:aws:execute-api:eu-west-2:111122223333:abc123/live/GET/x", "arn:aws:lambda:eu-west-2:111122223333:function:delivery",
        "arn:aws:sqs:eu-west-2:111122223333:olive", "arn:aws:ssm:eu-west-2:111122223333:parameter/app/live", "arn:aws:dynamodb:eu-west-1:111122223333:table/live",
      ] : [for pattern in one([for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s.Resource if can(s.Condition.ArnNotLike) && try(s.Action, "") == "*"]) : can(regex("^${replace(replace(pattern, ".", "\\."), "*", ".*")}$", arn))]
    ]))
    error_message = "The boundary's patterns reach names that are not the receiver's."
  }

  # AWS takes at most 6,144 characters in a managed policy, without spaces.
  assert {
    condition     = alltrue([for p in [aws_iam_policy.workload_boundary, aws_iam_policy.live_aws_apart, aws_iam_policy.site_apart, aws_iam_policy.guardrails] : length(p.policy) <= 6144])
    error_message = "A managed policy is longer than AWS takes."
  }

  assert {
    condition = (
      length([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "LiveAwsStateNotForTheNightOrApply"]) == 1
      && one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "OnlyOwnStateLiveAws"]).NotResource == ["arn:aws:s3:::tfstate-0a1b2c3d", "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-live/*"]
    )
    error_message = "The live feed's state is its own; the night and the apply of cloud-labs cannot touch it, its plan can only read it."
  }

  assert {
    condition = (
      aws_budgets_budget.live_aws.limit_amount == "2"
      && one(aws_budgets_budget.live_aws.cost_filter).values == tolist(["user:stack$live-aws"])
      && alltrue([for n in aws_budgets_budget.live_aws.notification : try(length(n.subscriber_email_addresses), 0) == 0 && n.subscriber_sns_topic_arns == toset([aws_sns_topic.live_aws_mail.arn])])
    )
    error_message = "2 USD a month for what carries the tag of the live feed, told through a topic: no address in the repo."
  }
}

run "undo" {
  command = apply

  variables {
    undo_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:undo:ref:refs/heads/main"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.undo.assume_role_policy).Statement[0].Condition.StringEquals == {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = var.undo_subject
        "token.actions.githubusercontent.com:ref" = "refs/heads/main"
      }
      && length(jsondecode(aws_iam_role.undo.assume_role_policy).Statement) == 1
      && aws_iam_role.undo.path == "/github-actions/"
      && contains(output.trusted_subjects, var.undo_subject)
      && jsondecode(file("../undo.json")) == { cloud-labs = { undo = var.undo_subject } }
    )
    error_message = "The undo's role trusts one literal subject, of cloud-labs, in the environment undo, on main."
  }

  # Nobody approves its jobs, so this is all that holds it: word for word, and nothing beside it but the guardrails' denies.
  assert {
    condition = (
      jsondecode(aws_iam_role_policy.undo.policy).Statement == [{
        Sid = "OnlyThePointer", Effect = "Allow", Action = ["lambda:GetAlias", "lambda:UpdateAlias"], Resource = "arn:aws:lambda:eu-west-2:111122223333:function:live-receiver"
      }]
      && aws_iam_role_policy_attachment.undo_guardrails.policy_arn == aws_iam_policy.guardrails.arn
    )
    error_message = "The undo's role may read and move the receiver's pointer, and nothing else."
  }
}

run "think" {
  command = apply

  variables {
    think_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:think:ref:refs/heads/main"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.think.assume_role_policy).Statement[0].Condition.StringEquals == {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = var.think_subject
        "token.actions.githubusercontent.com:ref" = "refs/heads/main"
      }
      && length(jsondecode(aws_iam_role.think.assume_role_policy).Statement) == 1
      && aws_iam_role.think.path == "/github-actions/"
      && contains(output.trusted_subjects, var.think_subject)
      && jsondecode(file("../repair.json")) == { cloud-labs = { think = var.think_subject } }
    )
    error_message = "The repair's role trusts one literal subject, of cloud-labs, in the environment think, on main."
  }

  # Nobody approves its jobs, and it has no guardrails, so this is all that holds it: word for word.
  assert {
    condition = jsondecode(aws_iam_role_policy.think.policy) == {
      Version = "2012-10-17"
      Statement = [
        {
          Sid    = "AskThroughTheProfile"
          Effect = "Allow"
          Action = ["bedrock:InvokeModelWithResponseStream"]
          Resource = [
            "arn:aws:bedrock:eu-west-2:111122223333:inference-profile/eu.anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-2:111122223333:project/default",
          ]
        },
        {
          Sid    = "AndItsModel"
          Effect = "Allow"
          Action = ["bedrock:InvokeModelWithResponseStream"]
          Resource = [
            "arn:aws:bedrock:eu-central-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-north-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-south-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-south-2::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-2::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-3::foundation-model/anthropic.claude-opus-5-5",
          ]
          Condition = { StringEquals = { "bedrock:InferenceProfileArn" = "arn:aws:bedrock:eu-west-2:111122223333:inference-profile/eu.anthropic.claude-opus-5-5" } }
        },
        {
          Sid       = "NothingElse"
          Effect    = "Deny"
          NotAction = ["bedrock:InvokeModelWithResponseStream"]
          Resource  = "*"
        },
        {
          Sid    = "NoOtherModel"
          Effect = "Deny"
          Action = "*"
          NotResource = [
            "arn:aws:bedrock:eu-west-2:111122223333:inference-profile/eu.anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-2:111122223333:project/default",
            "arn:aws:bedrock:eu-central-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-north-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-south-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-south-2::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-2::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-3::foundation-model/anthropic.claude-opus-5-5",
          ]
        },
        {
          Sid    = "NotWithoutTheProfile"
          Effect = "Deny"
          Action = ["bedrock:InvokeModelWithResponseStream"]
          Resource = [
            "arn:aws:bedrock:eu-central-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-north-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-south-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-south-2::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-1::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-2::foundation-model/anthropic.claude-opus-5-5",
            "arn:aws:bedrock:eu-west-3::foundation-model/anthropic.claude-opus-5-5",
          ]
          Condition = { StringNotEquals = { "bedrock:InferenceProfileArn" = "arn:aws:bedrock:eu-west-2:111122223333:inference-profile/eu.anthropic.claude-opus-5-5" } }
        },
      ]
    }
    error_message = "The repair's role may ask one model, through the EU profile, and nothing else."
  }

  # Every other role keeps the deny of every model, but for the costs', whose own policy denies all but one question about costs.
  assert {
    condition = (
      aws_iam_role_policy.think.role == "gha-cloud-labs-think"
      && !contains([for a in aws_iam_role_policy_attachment.ci : a.role], "gha-cloud-labs-think")
      && !contains([for p in aws_iam_role_policy.state : p.role], "gha-cloud-labs-think")
      && !contains(keys(aws_iam_role.ci), "cloud-labs/think")
      && length([for s in jsondecode(aws_iam_policy.guardrails.policy).Statement : s if s.Effect == "Deny" && contains(flatten([try(s.Action, "")]), "bedrock:Invoke*") && try(s.Resource, "") == "*"]) == 1
    )
    error_message = "The repair's role must be no tier, and the only one of GitHub's that may call a model."
  }
}

run "dns" {
  command = apply

  variables {
    dns_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:dns:ref:refs/heads/main"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.dns.assume_role_policy).Statement[0].Condition.StringEquals == {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = var.dns_subject
        "token.actions.githubusercontent.com:ref" = "refs/heads/main"
      }
      && aws_iam_role.dns.path == "/github-actions/"
      && contains(output.trusted_subjects, var.dns_subject)
      && jsondecode(file("../dns.json")) == { cloud-labs = { dns = var.dns_subject } }
    )
    error_message = "The domain's role trusts one literal subject, of cloud-labs, in the environment dns, on main."
  }

  assert {
    condition = (
      [for s in jsondecode(aws_iam_role_policy.dns.policy).Statement : [s.Sid, s.Action, s.Resource]] == [
        ["FindItsState", ["s3:ListBucket"], "arn:aws:s3:::tfstate-0a1b2c3d"],
        ["ItsState", ["s3:GetObject", "s3:PutObject"], "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-dns/*"],
        ["ReleaseItsLock", ["s3:DeleteObject"], "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-dns/*.tflock"],
      ]
      && alltrue([for s in jsondecode(aws_iam_role_policy.dns.policy).Statement : !can(s.Condition)])
      && alltrue([for s in jsondecode(aws_iam_role_policy.dns.policy).Statement : s.Effect == "Allow"])
      && aws_iam_role_policy_attachment.dns_guardrails.policy_arn == aws_iam_policy.guardrails.arn
    )
    error_message = "The domain's role reaches its own state and nothing else of AWS, under the same guardrails as every role."
  }

  assert {
    condition = (
      [for s in jsondecode(aws_iam_role_policy.dns_look.policy).Statement : [s.Effect, s.Action, s.Resource]] == [["Allow", ["s3:GetObject"], "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-dns/*"]]
      && aws_iam_role_policy.dns_look.role == aws_iam_role.ci["cloud-labs/plan"].name
    )
    error_message = "cloud-labs' plan role only reads the domain's state."
  }

  # The bucket keeps the domain's role to its state, the plan role to reading it, and the night and the apply out of it.
  assert {
    condition = (
      one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "OnlyOwnStateDns"]).NotResource == ["arn:aws:s3:::tfstate-0a1b2c3d", "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-dns/*"]
      && one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "OnlyOwnStateDns"]).Condition.ArnEquals["aws:PrincipalArn"] == "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-dns"
      && one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "DnsStateOnlyReadByTheLook"]).NotAction == ["s3:GetObject", "s3:ListBucket"]
      && contains(one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "DnsStateNotForTheNightOrApply"]).Condition.ArnEquals["aws:PrincipalArn"], "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-destroy")
      && contains(one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "DnsStateNotForTheNightOrApply"]).Condition.ArnEquals["aws:PrincipalArn"], "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-apply")
      && alltrue([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : !contains(flatten([lookup(s, "NotResource", [])]), "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-dns/*") if startswith(s.Sid, "OnlyOwnState") && !contains(["OnlyOwnStateDns", "OnlyOwnStateCloudLabs"], s.Sid)])
    )
    error_message = "The domain's state is its role's; cloud-labs' plan role only reads it, and the night and the apply never reach it."
  }
}

run "rejects_a_wrong_account_id" {
  command         = plan
  expect_failures = [var.account_id]

  variables {
    account_id = "my-account"
  }
}

run "rejects_wildcard_extras" {
  command         = plan
  expect_failures = [var.plan_extra, var.destroy_extra]

  variables {
    plan_extra    = ["s3:*"]
    destroy_extra = ["iam:PutRolePolicy"]
  }
}

run "rejects_too_many_apply_extras" {
  command         = plan
  expect_failures = [var.apply_extra]

  variables {
    apply_extra = [for n in range(5) : "arn:aws:iam::aws:policy/Extra${n}"]
  }
}

run "site_apart" {
  command = apply

  # Every role of the tiers but cloud-labs' apply, which may still deploy the site, the night's too.
  assert {
    condition = (
      toset([for a in aws_iam_role_policy_attachment.site_apart : a.role]) == toset([for k, r in aws_iam_role.ci : r.name if k != "cloud-labs/apply"])
      && length(aws_iam_role_policy_attachment.site_apart) == 14
      && contains([for a in aws_iam_role_policy_attachment.site_apart : a.role], "gha-cloud-labs-destroy")
      && alltrue([for a in aws_iam_role_policy_attachment.site_apart : a.policy_arn == "arn:aws:iam::111122223333:policy/github-actions/site-apart"])
    )
    error_message = "Every role of the pipelines but cloud-labs' apply carries site-apart, the night's included."
  }

  assert {
    condition = (
      jsondecode(aws_iam_policy.site_apart.policy).Statement == [{
        Sid       = "OnlyLookAtTheSite"
        Effect    = "Deny"
        NotAction = ["acm:Describe*", "acm:Get*", "acm:List*", "cloudfront:Describe*", "cloudfront:Get*", "cloudfront:List*", "s3:Get*", "s3:List*", "wafv2:Get*", "wafv2:List*"]
        Resource = [
          "arn:aws:s3:::cloud-labs-site-*", "arn:aws:cloudfront::111122223333:function/cloud-labs-site*", "arn:aws:cloudfront::111122223333:distribution/*",
          "arn:aws:cloudfront::111122223333:origin-access-control/*", "arn:aws:wafv2:us-east-1:111122223333:global/*",
          "arn:aws:acm:us-east-1:111122223333:certificate/*",
        ]
      }]
    )
    error_message = "The others may only look at the site's bucket and files, its distribution (any: no tag condition to trust), its two functions, the access controls, the free plan's firewall and the certificate of its name."
  }

  # What changes the site is not a look: each of these is refused to the others.
  assert {
    condition = alltrue([
      for a in [
        "s3:PutObject", "s3:DeleteObject", "s3:DeleteBucket", "s3:PutBucketPolicy", "s3:DeleteBucketPolicy", "s3:PutBucketPublicAccessBlock", "s3:PutLifecycleConfiguration",
        "cloudfront:UpdateDistribution", "cloudfront:DeleteDistribution", "cloudfront:CreateInvalidation", "cloudfront:TagResource", "cloudfront:UntagResource",
        "cloudfront:UpdateFunction", "cloudfront:PublishFunction", "cloudfront:DeleteFunction", "cloudfront:UpdateOriginAccessControl", "cloudfront:DeleteOriginAccessControl",
        "cloudfront:AssociateDistributionWebACL", "wafv2:UpdateWebACL", "wafv2:PutLoggingConfiguration", "wafv2:DeleteWebACL", "wafv2:AssociateWebACL",
        "acm:DeleteCertificate", "acm:RequestCertificate", "acm:ImportCertificate", "acm:RenewCertificate", "acm:ExportCertificate", "acm:UpdateCertificateOptions",
        "acm:AddTagsToCertificate", "acm:RemoveTagsFromCertificate",
      ] : !anytrue([for d in one([for s in jsondecode(aws_iam_policy.site_apart.policy).Statement : s.NotAction if s.Sid == "OnlyLookAtTheSite"]) : can(regex("^${replace(d, "*", ".*")}$", a))])
    ])
    error_message = "A change of the site counts as a look."
  }

  assert {
    condition = (
      # No exception: not even the receiver's roles. All of the site but its certificate, for which the boundary has no room.
      one([for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s if try(s.Action, "") == "*" && !can(s.Condition) && try(s.Resource, "") != "*"]) == {
        Effect = "Deny"
        Action = "*"
        Resource = concat([for r in one([for s in jsondecode(aws_iam_policy.site_apart.policy).Statement : s.Resource if s.Sid == "OnlyLookAtTheSite"]) : r if r != "arn:aws:acm:us-east-1:111122223333:certificate/*"], [
          "arn:aws:cloudwatch:*:*:*:arena-*", "arn:aws:lambda:*:*:*:arena-*", "arn:aws:events:*:*:*/arena-*", "arn:aws:logs:*:*:*/arena-*",
          "arn:aws:ssm:*:*:*/arena*", "arn:aws:sns:*:*:arena-*", "arn:aws:dynamodb:eu-west-2:*:table/arena-*", "arn:aws:s3:::arena-results-*",
          "arn:aws:iam::*:role/workload/arena-*",
        ])
      }
    )
    error_message = "No role that a pipeline makes may do anything to the site (but its certificate, which ACM keeps while it is used), the receiver's roles included."
  }
}

run "site_identity" {
  command = apply

  assert {
    condition = (
      jsondecode(aws_iam_role.site.assume_role_policy).Statement == [{
        Effect    = "Allow"
        Principal = { Federated = "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com" }
        Action    = "sts:AssumeRoleWithWebIdentity"
        Condition = { StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:site:ref:refs/heads/main"
          "token.actions.githubusercontent.com:ref" = "refs/heads/main"
        } }
      }]
      && aws_iam_role.site.path == "/github-actions/"
      && contains(output.trusted_subjects, "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:site:ref:refs/heads/main")
      && jsondecode(file("../site.json")) == { cloud-labs = { site = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:site:ref:refs/heads/main" } }
    )
    error_message = "The site's role trusts one literal subject, of cloud-labs, in the environment site, on main."
  }

  assert {
    condition = (
      aws_iam_role_policy_attachment.site_guardrails.policy_arn == aws_iam_policy.guardrails.arn
      && aws_iam_role_policy_attachment.site_live_apart.policy_arn == aws_iam_policy.live_aws_apart.arn
      && aws_iam_role_policy_attachment.site_arena_apart.policy_arn == aws_iam_policy.arena_apart.arn
      && alltrue([for a in [aws_iam_role_policy_attachment.site_guardrails, aws_iam_role_policy_attachment.site_live_apart, aws_iam_role_policy_attachment.site_arena_apart] : a.role == "gha-cloud-labs-site"])
      && aws_iam_role_policy.site.role == "gha-cloud-labs-site"
    )
    error_message = "The site's role carries the guardrails and the denies that keep others off the receivers and the arena."
  }

  # No service-wide wildcard, no right over IAM, no role to take or hand on, and only these act on everything.
  assert {
    condition = (
      alltrue([for s in jsondecode(aws_iam_role_policy.site.policy).Statement : s.Effect == "Allow" && !can(s.NotAction) && !can(s.NotResource)])
      && alltrue([for a in flatten([for s in jsondecode(aws_iam_role_policy.site.policy).Statement : s.Action]) : !strcontains(a, "*") && !startswith(a, "iam:") && !startswith(a, "sts:")])
      && toset(flatten([for s in jsondecode(aws_iam_role_policy.site.policy).Statement : s.Action if s.Resource == "*"])) == toset(["pricingplanmanager:ListSubscriptions"])
      # It changes what exists: nothing is created, deleted or tagged, and no rule of the bucket, the distribution or a certificate changes.
      && toset([for a in flatten([for s in jsondecode(aws_iam_role_policy.site.policy).Statement : s.Action]) : a if length(regexall(":(Get|List|Describe)", a)) == 0]) == toset([
        "cloudfront:CreateInvalidation", "cloudfront:PublishFunction", "cloudfront:UpdateFunction", "s3:DeleteObject", "s3:PutObject",
      ])
    )
    error_message = "The site's role may do more than deploy the site."
  }

  assert {
    condition = (
      one([for s in jsondecode(aws_iam_role_policy.site.policy).Statement : s.Condition if s.Sid == "EmptyTheSitesCache"]) == { StringEquals = { "aws:ResourceTag/stack" = "site" } }
      && strcontains(file("../../site/infra/aws/versions.tf"), "stack      = \"site\"")
    )
    error_message = "The cache of the site's distribution alone, by the tag that its stack gives it."
  }

  # AWS counts a policy without spaces: 6,144 characters for a managed one, and the inline one is held to the same.
  assert {
    condition     = alltrue([for p in [aws_iam_policy.guardrails.policy, aws_iam_policy.live_aws_apart.policy, aws_iam_policy.arena_apart.policy, aws_iam_policy.site_apart.policy, aws_iam_role_policy.site.policy] : length(p) <= 6144])
    error_message = "A policy of the site's role is too long."
  }

  # Its own state, one key and its lock, here and in the bucket's policy.
  assert {
    condition = (
      [for s in jsondecode(aws_iam_role_policy.site.policy).Statement : [s.Sid, s.Action, s.Resource] if contains(["FindItsState", "ItsState", "ReleaseItsLock"], s.Sid)] == [
        ["FindItsState", ["s3:ListBucket"], "arn:aws:s3:::tfstate-0a1b2c3d"],
        ["ItsState", ["s3:GetObject", "s3:PutObject"], ["arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs/site/terraform.tfstate", "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs/site/terraform.tfstate.tflock"]],
        ["ReleaseItsLock", ["s3:DeleteObject"], "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs/site/terraform.tfstate.tflock"],
      ]
      && one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "OnlyOwnStateSite"]).NotResource == [
        "arn:aws:s3:::tfstate-0a1b2c3d", "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs/site/terraform.tfstate", "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs/site/terraform.tfstate.tflock",
      ]
      && one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "OnlyOwnStateSite"]).Condition.ArnEquals["aws:PrincipalArn"] == "arn:aws:iam::111122223333:role/github-actions/gha-cloud-labs-site"
    )
    error_message = "The site's role reaches its own state and no other."
  }
}

run "arena" {
  command = apply

  variables {
    arena_subject = "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:arena:ref:refs/heads/main"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.arena.assume_role_policy).Statement[0].Condition.StringEquals == {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = var.arena_subject
        "token.actions.githubusercontent.com:ref" = "refs/heads/main"
      }
      && length(jsondecode(aws_iam_role.arena.assume_role_policy).Statement) == 1
      && aws_iam_role.arena.path == "/github-actions/"
      && contains(output.trusted_subjects, var.arena_subject)
      && jsondecode(file("../arena.json")) == { cloud-labs = { arena = var.arena_subject } }
      && aws_iam_role_policy_attachment.arena_guardrails.policy_arn == aws_iam_policy.guardrails.arn
      && aws_iam_role_policy_attachment.arena_live_apart.policy_arn == aws_iam_policy.live_aws_apart.arn
    )
    error_message = "The arena's role trusts one literal subject and carries the guardrails and the receiver's denies."
  }

  # By name, but for the reads that AWS checks against no resource.
  assert {
    condition = (
      alltrue([for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : alltrue([for r in flatten([s.Resource]) : strcontains(r, "arena") || r == "arn:aws:s3:::tfstate-0a1b2c3d"]) if s.Sid != "ReadsOfNoResource"])
      && one([for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : s.Action if s.Sid == "ReadsOfNoResource"]) == ["cloudwatch:GetMetricStatistics", "lambda:GetAccountSettings", "lambda:ListEventSourceMappings", "logs:DescribeLogGroups"]
      && one([for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : s.Resource if contains(flatten([s.Action]), "lambda:InvokeFunction")]) == "arn:aws:lambda:eu-west-2:111122223333:function:arena-door"
      && one([for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : s.Condition if s.Sid == "HoldTheArena"]) == { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = ["now"] } }
      && !anytrue(flatten([for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : [for a in flatten([s.Action]) : contains(["dynamodb:DeleteTable", "s3:DeleteBucket", "s3:DeleteBucketPolicy", "s3:Get*", "lambda:DeleteFunction", "iam:*"], a)] if s.Effect == "Allow"]))
      && length(jsonencode(jsondecode(aws_iam_role_policy.arena.policy))) <= 10240
      && [for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : [s.Effect, s.Action, s.Resource] if anytrue([for r in flatten([s.Resource]) : strcontains(r, "arena-results")])] == [["Deny", "s3:*", ["arn:aws:s3:::arena-results-*", "arn:aws:s3:::arena-results-*/*"]]]
      && { for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : s.Sid => s.Condition if contains(flatten([s.Action]), "lambda:AddPermission") } == {
        OnlyThePublicAddresses        = { StringEquals = { "lambda:Principal" = "*", "lambda:FunctionUrlAuthType" = "NONE" } }
        OnlyThroughThePublicAddresses = { StringEquals = { "lambda:Principal" = "*" }, BoolIfExists = { "lambda:InvokedViaFunctionUrl" = "true" }, "ForAllValues:StringEquals" = { "lambda:FunctionUrlAuthType" = ["NONE"] } }
        OnlyTheClockStartsTheReset    = { StringEquals = { "lambda:Principal" = "events.amazonaws.com" } }
      }
      && { for s in jsondecode(aws_iam_role_policy.arena.policy).Statement : s.Sid => s.Condition.StringEquals["iam:PassedToService"] if contains(flatten([s.Action]), "iam:PassRole") } == {
        PassTheFunctionsTheirRoles = "lambda.amazonaws.com"
        PassTheRuleItsRole         = "events.amazonaws.com"
      }
    )
    error_message = "The arena's role acts on arena names, calls only the door, holds only the item now, and deletes no table, bucket or function."
  }

  assert {
    condition = (
      { for k, r in aws_iam_role.arena_part : k => [r.name, r.path, r.permissions_boundary, jsondecode(r.assume_role_policy).Statement[0].Principal.Service] } == {
        for k, v in {
          door       = ["arena-door", "lambda.amazonaws.com"]
          round      = ["arena-round", "lambda.amazonaws.com"]
          judge      = ["arena-judge", "lambda.amazonaws.com"]
          reset      = ["arena-reset", "lambda.amazonaws.com"]
          target     = ["arena-target", "lambda.amazonaws.com"]
          healer     = ["arena-healer", "lambda.amazonaws.com"]
          stop       = ["arena-stop", "ssm.amazonaws.com"]
          start_stop = ["arena-start-stop", "events.amazonaws.com"]
        } : k => [v[0], "/workload/", "arn:aws:iam::111122223333:policy/github-actions/arena-boundary", v[1]]
      }
      && alltrue([for k, r in aws_iam_role.arena_part : jsondecode(r.assume_role_policy).Statement[0].Condition == { StringEquals = { "aws:SourceAccount" = "111122223333" } } if contains(["stop", "start_stop"], k)])
    )
    error_message = "Eight roles of the arena: one service each, under the arena's boundary."
  }

  # Each role reaches arena names alone, the key that opens its secret aside, and the healer never the rounds.
  assert {
    condition = (
      alltrue([for p in aws_iam_role_policy.arena_part : alltrue([for s in jsondecode(p.policy).Statement : alltrue([for r in flatten([s.Resource]) : strcontains(r, "arena") || contains(["OpenItsSecret", "StartTheRunbook"], s.Sid)])])])
      && !anytrue([for s in jsondecode(aws_iam_role_policy.arena_part["door"].policy).Statement : contains(flatten([s.Resource]), "arn:aws:lambda:eu-west-2:111122223333:function:arena-target")])
      && one([for s in jsondecode(aws_iam_role_policy.arena_part["healer"].policy).Statement : s if s.Sid == "NeverTheRounds"]).Effect == "Deny"
      && !anytrue(flatten([for s in jsondecode(aws_iam_role_policy.arena_part["target"].policy).Statement : [for r in flatten([s.Resource]) : strcontains(r, "records-none")]]))
      && toset([for k, p in aws_iam_role_policy.arena_part : k if strcontains(p.policy, "ssm:GetParameter")]) == toset(["round", "reset", "target"])
    )
    error_message = "The arena's roles reach only the arena, and only the three that sign read the secret."
  }

  # The results: added by two roles, never changed or taken away, under rules that no pipeline may touch.
  assert {
    condition = (
      aws_s3_bucket.arena_results.bucket == "arena-results-0a1b2c3d"
      && aws_s3_bucket_versioning.arena_results.versioning_configuration[0].status == "Enabled"
      && aws_s3_bucket_public_access_block.arena_results.block_public_acls
      && aws_s3_bucket_public_access_block.arena_results.block_public_policy
      && aws_s3_bucket_public_access_block.arena_results.ignore_public_acls
      && aws_s3_bucket_public_access_block.arena_results.restrict_public_buckets
      && aws_s3_bucket_policy.arena_results.bucket == "arena-results-0a1b2c3d"
      && jsonencode(jsondecode(aws_s3_bucket_policy.arena_results.policy)) == jsonencode({
        Version = "2012-10-17"
        Statement = [
          { Sid = "NoWritingOver", Effect = "Deny", Principal = "*", Action = "s3:PutObject", Resource = "arn:aws:s3:::arena-results-0a1b2c3d/*", Condition = { Null = { "s3:if-none-match" = "true" }, Bool = { "s3:ObjectCreationOperation" = "true" } } },
          { Sid = "NoTakingAway", Effect = "Deny", Principal = "*", Action = ["s3:DeleteObject", "s3:DeleteObjectVersion"], Resource = "arn:aws:s3:::arena-results-0a1b2c3d/*" },
          { Sid = "OnlyTheTwoThatPublish", Effect = "Deny", Principal = "*", Action = "s3:PutObject", Resource = "arn:aws:s3:::arena-results-0a1b2c3d/*", Condition = { ArnNotEquals = { "aws:PrincipalArn" = ["arn:aws:iam::111122223333:role/workload/arena-judge", "arn:aws:iam::111122223333:role/workload/arena-reset"] } } },
          { Sid = "PipelinesCannotChangeTheBucket", Effect = "Deny", Principal = "*", NotAction = ["s3:GetBucket*", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration", "s3:ListBucket"], Resource = "arn:aws:s3:::arena-results-0a1b2c3d", Condition = { ArnLike = { "aws:PrincipalArn" = ["arn:aws:iam::111122223333:role/github-actions/*", "arn:aws:iam::111122223333:role/workload/arena-*"] } } },
          { Sid = "NotThroughAnAccessPoint", Effect = "Deny", Principal = "*", Action = "s3:*", Resource = ["arn:aws:s3:::arena-results-0a1b2c3d", "arn:aws:s3:::arena-results-0a1b2c3d/*"], Condition = { Null = { "s3:DataAccessPointArn" = "false" } } },
          { Sid = "TlsOnly", Effect = "Deny", Principal = "*", Action = "s3:*", Resource = ["arn:aws:s3:::arena-results-0a1b2c3d", "arn:aws:s3:::arena-results-0a1b2c3d/*"], Condition = { Bool = { "aws:SecureTransport" = "false" } } },
        ]
      })
    )
    error_message = "A round's result could be changed, taken away or written by someone else."
  }

  # What the runbooks act as: it changes copies, and looks at two copies and at one alarm.
  assert {
    condition = (
      jsonencode(jsondecode(aws_iam_role_policy.arena_part["stop"].policy).Statement) == jsonencode([
        { Sid = "LookAtTheCopies", Effect = "Allow", Action = ["lambda:GetFunctionConcurrency"], Resource = ["arn:aws:lambda:eu-west-2:111122223333:function:arena-reset", "arn:aws:lambda:eu-west-2:111122223333:function:arena-door"] },
        { Sid = "LookAtTheDoorsAlarm", Effect = "Allow", Action = ["cloudwatch:DescribeAlarms"], Resource = "arn:aws:cloudwatch:eu-west-2:111122223333:alarm:arena-requests-door-a-day" },
        { Sid = "OnlyTheCopies", Effect = "Allow", Action = ["lambda:PutFunctionConcurrency"], Resource = [for name in ["target", "door", "round", "healer", "reset"] : "arn:aws:lambda:eu-west-2:111122223333:function:arena-${name}"] },
      ])
      && alltrue([for s in jsondecode(aws_iam_policy.arena_boundary.policy).Statement : contains(flatten([try(s.Resource, s.NotResource)]), "arn:aws:cloudwatch:eu-west-2:111122223333:alarm:arena-requests-door-a-day") if contains(["TheArena", "NothingElse"], s.Sid)])
    )
    error_message = "The role of the runbooks may more, or less, than copies and one alarm."
  }

  # What a role allows, its boundary allows too: else the arena would fail at run time.
  assert {
    condition = alltrue(flatten([
      for p in aws_iam_role_policy.arena_part : [
        for s in jsondecode(p.policy).Statement : [
          for a in flatten([s.Action]) : anytrue([for b in jsondecode(aws_iam_policy.arena_boundary.policy).Statement : contains(flatten([b.Action]), a) if b.Effect == "Allow"])
        ] if s.Effect == "Allow"
      ]
    ]))
    error_message = "A right of a role is missing in the arena's boundary."
  }

  assert {
    condition = (
      toset([for a in aws_iam_role_policy_attachment.arena_apart : a.role]) == toset([for r in aws_iam_role.ci : r.name])
      && length(aws_iam_role_policy_attachment.arena_apart) == 15
      && alltrue([for s in jsondecode(aws_iam_policy.arena_apart.policy).Statement : s.Effect == "Deny"])
      && alltrue([for a in ["lambda:InvokeFunction", "lambda:UpdateFunctionCode", "lambda:UpdateAlias", "lambda:PutFunctionConcurrency", "dynamodb:DeleteTable", "dynamodb:Scan", "dynamodb:Query", "s3:PutObject", "s3:PutBucketPolicy", "ssm:GetParameter", "ssm:StartAutomationExecution", "iam:PassRole", "iam:UpdateAssumeRolePolicy", "iam:PutRolePermissionsBoundary", "logs:GetLogEvents", "cloudwatch:SetAlarmState", "events:RemoveTargets", "sns:Publish"] :
        !anytrue([for d in one([for s in jsondecode(aws_iam_policy.arena_apart.policy).Statement : s.NotAction if s.Sid == "OnlyLookAtTheArena"]) : can(regex("^${replace(d, "*", ".*")}$", a))])
      ])
    )
    error_message = "Every role of the pipelines may only look at the arena."
  }

  # Of the arena's objects the plan alone may read any.
  assert {
    condition     = one([for s in jsondecode(aws_iam_policy.arena_apart.policy).Statement : s if s.Sid == "OnlyThePlanReadsAResult"]).Condition.ArnNotEquals["aws:PrincipalArn"] == local.role_arns["cloud-labs/plan"]
    error_message = "Only the plan reads a result."
  }

  assert {
    condition     = alltrue([for p in [aws_iam_policy.workload_boundary, aws_iam_policy.arena_boundary, aws_iam_policy.arena_apart] : length(p.policy) <= 6144])
    error_message = "A managed policy is longer than AWS takes."
  }

  # The boundary of the roles that pipelines make names the arena by pattern: every resource of it has to match one.
  assert {
    condition = alltrue([
      for arn in one([for s in jsondecode(aws_iam_policy.arena_apart.policy).Statement : s.Resource if s.Sid == "OnlyLookAtTheArena"]) :
      anytrue([for pattern in one([for s in jsondecode(aws_iam_policy.workload_boundary.policy).Statement : s.Resource if try(s.Action, "") == "*" && !can(s.Condition) && try(s.Resource, "") != "*"]) : can(regex("^${replace(replace(pattern, ".", "\\."), "*", ".*")}$", arn))])
    ])
    error_message = "A resource of the arena is not in the boundary's deny."
  }

  assert {
    condition = (
      one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "OnlyOwnStateArena"]).NotResource == ["arn:aws:s3:::tfstate-0a1b2c3d", "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-live/arena/*"]
      && one([for s in jsondecode(aws_s3_bucket_policy.state.policy).Statement : s if s.Sid == "ArenaStateNotForLiveAws"]).Resource == "arn:aws:s3:::tfstate-0a1b2c3d/cloud-labs-live/arena/*"
      && aws_budgets_budget.arena.limit_amount == "8"
      && one(aws_budgets_budget.arena.cost_filter).values == tolist(["user:stack$arena"])
    )
    error_message = "The arena's state is its own, and its budget counts its tag."
  }
}

run "only_the_arenas_distribution_may_call_the_door" {
  command = apply

  assert {
    condition = (
      !aws_cloudfront_distribution.arena.enabled && !aws_cloudfront_distribution.arena.is_ipv6_enabled
      && aws_cloudfront_origin_access_control.arena.origin_access_control_origin_type == "lambda"
      && aws_cloudfront_origin_access_control.arena.signing_behavior == "always"
      && alltrue([for p in [aws_lambda_permission.arena_door, aws_lambda_permission.arena_door_through] :
        p.function_name == "arena-door" && p.principal == "cloudfront.amazonaws.com" && p.source_arn == aws_cloudfront_distribution.arena.arn
      ])
    )
    error_message = "The door's address is called by one distribution, switched off until it is on the free plan."
  }
}
