output "app_url" {
  value = "http://localhost:28080"
}

output "grafana_admin_password" {
  description = "Read it with: terraform output -raw grafana_admin_password"
  value       = random_password.grafana.result
  sensitive   = true
}
