output "deploy_identity_client_id" {
  value       = module.deploy_identity.client_id
  description = "Client ID of the deploy identity (the organization variable AZURE_CLIENT_ID holds it too)."
}

output "deploy_identity_principal_id" {
  value       = module.deploy_identity.principal_id
  description = "Object ID of the deploy identity."
}

output "deploy_oidc_subjects" {
  value       = module.deploy_identity.subjects
  description = "Expected OIDC subject per repository; compare it with the subject claim line of the azure/login log."
}
