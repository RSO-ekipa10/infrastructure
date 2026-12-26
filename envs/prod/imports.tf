# Takes rso-rg and rso-cluster into the state; to be removed once that is done.
#
#  1. The cluster has to run (cluster.tf says why): az aks show -g rso-rg -n rso-cluster --query
#     powerState.code -o tsv prints Running.
#  2. terraform -chdir=envs/prod plan -out=plan.tfplan
#     Wanted: "2 to import, 2 to add, 0 to change, 0 to destroy". A "~" is a value that differs from
#     Azure: write Azure's value into cluster.tf, never accept the change. Look at both maintenance
#     windows (a missing block DELETES the window in Azure), node_provisioning_profile and
#     auto_scaler_profile; storage_profile and load_balancer_profile must not show up.
#  3. Apply that plan: it writes the state and changes nothing in Azure. The next plan says "No
#     changes".

import {
  to = azurerm_resource_group.rso
  id = "/subscriptions/${var.subscription_id}/resourceGroups/rso-rg"
}

import {
  to = azurerm_kubernetes_cluster.rso
  id = "/subscriptions/${var.subscription_id}/resourceGroups/rso-rg/providers/Microsoft.ContainerService/managedClusters/rso-cluster"
}
