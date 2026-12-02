output "deploy_identity_client_id" {
  value       = module.deploy_identity.client_id
  description = "Client ID of the test deploy identity (the test organization's variable AZURE_CLIENT_ID holds it too)."
}

output "deploy_identity_principal_id" {
  value       = module.deploy_identity.principal_id
  description = "Object ID of the test deploy identity."
}

output "deploy_oidc_subjects" {
  value       = module.deploy_identity.subjects
  description = "Expected OIDC subject per repository of the test organization; compare it with the subject claim line of the azure/login log."
}
