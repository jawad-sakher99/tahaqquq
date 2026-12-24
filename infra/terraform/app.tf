resource "random_password" "database" {
  length = 40
  # The password becomes part of a URL.
  special = false
}

resource "random_password" "secret_key" {
  length  = 64
  special = false
}

resource "kubernetes_secret_v1" "app" {
  metadata {
    name      = "tahaqquq"
    namespace = kubernetes_namespace_v1.this["app"].metadata[0].name
  }

  data = {
    POSTGRES_PASSWORD = random_password.database.result
    DATABASE_URL      = "postgresql+psycopg://tahaqquq:${random_password.database.result}@postgres:5432/tahaqquq"
    SECRET_KEY        = random_password.secret_key.result
  }
}

resource "helm_release" "local_services" {
  name        = "local-services"
  namespace   = kubernetes_namespace_v1.this["app"].metadata[0].name
  chart       = "${local.infra}/helm/local-services"
  description = "Chart ${local.chart_hash["local-services"]}"
  max_history = 5
  # Includes the first download of the images, like the other charts.
  timeout = 1800

  values = [yamlencode({
    existingSecret = kubernetes_secret_v1.app.metadata[0].name
    mailpit        = { ingress = { host = "mail.${local.ops_domain}", annotations = local.protected_ingress } }
  })]
}

resource "helm_release" "app" {
  name        = "tahaqquq"
  namespace   = kubernetes_namespace_v1.this["app"].metadata[0].name
  chart       = "${local.infra}/helm/tahaqquq"
  description = "Chart ${local.chart_hash["tahaqquq"]}"
  max_history = 5
  # A release that does not become healthy is rolled back.
  atomic = true

  values = [
    file("${local.infra}/helm/tahaqquq/values-local.yaml"),
    yamlencode({
      image          = { tag = var.image_tag }
      existingSecret = kubernetes_secret_v1.app.metadata[0].name
      networkPolicy  = { monitoringNamespace = kubernetes_namespace_v1.this["ops"].metadata[0].name }
    }),
  ]

  # The migration hook needs a running database.
  depends_on = [helm_release.local_services]
}
