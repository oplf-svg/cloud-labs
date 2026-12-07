# Free: 100 GB a month, and no way to pay for more. What visitors get when that is used up, Microsoft's page does not say.
resource "azapi_resource" "site" {
  type      = "Microsoft.Web/staticSites@2024-11-01"
  name      = "cloud-labs-site"
  parent_id = "/subscriptions/${var.subscription_id}/resourceGroups/rg-cloud-labs"

  # Where Azure keeps the settings. There is no London to choose, and the files are served from everywhere.
  location = "centralus"

  body = {
    sku = {
      name = "Free"
      tier = "Free"
    }
    properties = {
      allowConfigFileUpdates   = true
      stagingEnvironmentPolicy = "Disabled"
    }
  }

  tags = {
    managed-by = "terraform"
    stack      = "site"
  }

  # Nothing else is read back, so nothing else ends up in the state.
  response_export_values = {
    host = "properties.defaultHostname"
  }
}

# The copy's own name, azure.oplf.dev, beside the azurestaticapps.net address, which keeps working. Azure checks that the
# name is a CNAME of the site's own host (made by the dns stack) and then makes and renews a free certificate itself, expected
# to come from DigiCert, which the zone's CAA allows (Microsoft names DigiCert for App Service's and Container Apps' free
# certificates; its pages on Static Web Apps name no CA). So deploy.py gives the name only once DNS says so; until then there
# is nothing here.
resource "azapi_resource" "domain" {
  count = var.domain == null ? 0 : 1

  type      = "Microsoft.Web/staticSites/customDomains@2024-11-01"
  name      = var.domain
  parent_id = azapi_resource.site.id

  body = {
    properties = {
      validationMethod = "cname-delegation"
    }
  }

  # Azure checks the name before it answers. A check that hangs (as when a CAA record refuses its CA) fails the deploy after
  # 15 minutes instead of 30 (azapi's default); site/README.md says what to do then.
  timeouts {
    create = "15m"
  }
}
