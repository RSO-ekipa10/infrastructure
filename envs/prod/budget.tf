# A mail when a month gets expensive. It stops nothing, and it comes a day or two late: Azure knows a cost after 8 to 24
# hours and compares once a day. The stop after four hours (repository deployments) is what limits a single day.
#
# The whole subscription, not rso-rg: the nodes and their disks are in a group that AKS made (cluster.tf), and the export
# in rso-functions-rg. The amounts are in the currency of the bill, before the student credit.

resource "azurerm_consumption_budget_subscription" "month" {
  name            = "chance-month"
  subscription_id = "/subscriptions/${data.azurerm_client_config.current.subscription_id}"
  amount          = 40
  time_grain      = "Monthly"

  time_period {
    # Azure wants the first day of a month, and none before the current one.
    start_date = formatdate("YYYY-MM-'01T00:00:00Z'", plantimestamp())
  }

  # The role and no address: this repository is public.
  dynamic "notification" {
    for_each = {
      half     = { threshold = 50, type = "Actual" }
      all      = { threshold = 100, type = "Actual" }
      expected = { threshold = 100, type = "Forecasted" }
    }

    content {
      operator       = "GreaterThanOrEqualTo"
      threshold      = notification.value.threshold
      threshold_type = notification.value.type
      contact_roles  = ["Owner"]
    }
  }

  lifecycle {
    ignore_changes = [time_period] # the next month's first day would make a new budget
  }
}
