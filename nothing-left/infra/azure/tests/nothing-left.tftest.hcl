# Against a stand-in for Azure. Nothing real is called.
mock_provider "azapi" {}

variables {
  subscription_id = "11111111-2222-3333-4444-555555555555"
}

run "stays_in_the_group_of_this_repo" {
  command = plan

  assert {
    condition     = azapi_resource.nothing_left.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-cloud-labs"
    error_message = "The identities have rights in one resource group only."
  }
}

run "lets_nothing_through_and_is_attached_to_nothing" {
  command = plan

  assert {
    condition     = azapi_resource.nothing_left.type == "Microsoft.Network/networkSecurityGroups@2024-05-01" && length(azapi_resource.nothing_left.body.properties.securityRules) == 0
    error_message = "One group of rules with no rule in it, which costs nothing."
  }

  assert {
    condition     = azapi_resource.nothing_left.location == "uksouth"
    error_message = "In London, like everything else."
  }
}

run "refuses_what_is_no_subscription" {
  command = plan

  variables {
    subscription_id = "rg-cloud-labs"
  }

  expect_failures = [var.subscription_id]
}
