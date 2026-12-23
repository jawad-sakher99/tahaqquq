output "app_url" {
  value = "http://localhost:28080"
}

output "tool_urls" {
  value = { for name in ["grafana", "prometheus", "mail"] : name => local.ops_url[name] }
}

output "sign_in" {
  description = "Users of the internal tools. Read them with: terraform output sign_in"
  value       = { for name in keys(local.users) : "${name}@tahaqquq.example" => random_password.user[name].result }
  sensitive   = true
}

# Grafana's own admin, for a port-forward when the sign-in is broken.
output "grafana_admin_password" {
  description = "Read it with: terraform output -raw grafana_admin_password"
  value       = random_password.grafana.result
  sensitive   = true
}
