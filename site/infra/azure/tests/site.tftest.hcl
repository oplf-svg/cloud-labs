# Against a stand-in for Azure. Nothing real is called.
mock_provider "azapi" {
  mock_resource "azapi_resource" {
    defaults = {
      id     = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs/providers/Microsoft.Web/staticSites/cloud-labs-site"
      output = { host = "example.azurestaticapps.net" }
    }
  }
}

variables {
  subscription_id = "11111111-2222-3333-4444-555555555555"
}

run "costs_nothing" {
  assert {
    condition     = azapi_resource.site.body.sku == { name = "Free", tier = "Free" }
    error_message = "Only the free plan has no overage charges."
  }
}

run "stays_in_the_group_of_this_repo" {
  command = plan

  assert {
    condition     = azapi_resource.site.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs"
    error_message = "The pipeline has rights in one resource group only."
  }
}

run "serves_one_version_only" {
  command = plan

  assert {
    condition     = azapi_resource.site.body.properties.stagingEnvironmentPolicy == "Disabled"
    error_message = "Nothing but the approved version may be reachable."
  }
}

run "keeps_no_key_in_the_state" {
  command = plan

  assert {
    condition     = azapi_resource.site.response_export_values == { host = "properties.defaultHostname" }
    error_message = "Only the host name may be read back."
  }
}

run "refuses_another_kind_of_id" {
  command         = plan
  expect_failures = [var.subscription_id]

  variables {
    subscription_id = "my subscription"
  }
}

run "has_no_name_of_its_own_until_dns_has_one" {
  command = plan

  assert {
    condition     = length(azapi_resource.domain) == 0
    error_message = "Without the name, nothing asks Azure for one."
  }
}

run "answers_as_its_own_name" {
  command = plan

  override_resource {
    target = azapi_resource.site
    values = {
      id     = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs/providers/Microsoft.Web/staticSites/cloud-labs-site"
      output = { host = "example.azurestaticapps.net" }
    }
  }

  variables {
    domain = "azure.oplf.dev"
  }

  assert {
    condition = (
      azapi_resource.domain[0].type == "Microsoft.Web/staticSites/customDomains@2024-11-01"
      && azapi_resource.domain[0].name == "azure.oplf.dev"
      && azapi_resource.domain[0].parent_id == azapi_resource.site.id
      && azapi_resource.domain[0].body == { properties = { validationMethod = "cname-delegation" } }
    )
    error_message = "The name is added to the site and proven by its CNAME; Azure makes the certificate."
  }

  assert {
    condition     = azapi_resource.site.body.properties.stagingEnvironmentPolicy == "Disabled"
    error_message = "The site itself stays as it is."
  }
}

run "refuses_a_name_that_is_not_a_host" {
  command         = plan
  expect_failures = [var.domain]

  variables {
    domain = "https://azure.oplf.dev/"
  }
}
