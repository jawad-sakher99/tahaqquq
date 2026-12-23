# Prometheus and Grafana only, with the rules and dashboards that Compose uses too. No Alertmanager, no exporters, no disks.
# Helm cannot read files outside a chart. Terraform can, so nothing is copied.
locals {
  observability = "${local.infra}/observability"
  alerts        = file("${local.observability}/prometheus/alerts.yml")
}

resource "helm_release" "prometheus" {
  name        = "prometheus"
  namespace   = kubernetes_namespace_v1.this["ops"].metadata[0].name
  repository  = "https://prometheus-community.github.io/helm-charts"
  chart       = "prometheus"
  version     = "31.3.1"
  max_history = 5
  timeout     = 600

  values = [yamlencode({
    alertmanager             = { enabled = false }
    kube-state-metrics       = { enabled = false }
    prometheus-node-exporter = { enabled = false }
    prometheus-pushgateway   = { enabled = false }
    configmapReload          = { prometheus = { enabled = false } }
    # The targets are found by DNS, so Prometheus needs no rights in the cluster.
    rbac = { create = false }

    server = {
      # Grafana's data source, shared with Compose, asks http://prometheus:9090.
      fullnameOverride              = "prometheus"
      service                       = { servicePort = 9090 }
      automountServiceAccountToken  = false
      enableServiceLinks            = false
      extraFlags                    = []
      global                        = { scrape_interval = "15s", evaluation_interval = "15s" }
      persistentVolume              = { enabled = false }
      emptyDir                      = { sizeLimit = "1Gi" }
      retention                     = "7d"
      retentionSize                 = "512MB"
      readinessProbeInitialDelay    = 5
      terminationGracePeriodSeconds = 30
      # Without the reload container, new rules need a new pod.
      podAnnotations = { "checksum/alerts" = sha1(local.alerts) }
      resources = {
        requests = { cpu = "50m", memory = "128Mi" }
        limits   = { memory = "384Mi" }
      }
    }

    # The chart's own jobs watch the whole cluster.
    scrapeConfigs = { for name in [
      "prometheus", "kubernetes-api-servers", "kubernetes-nodes", "kubernetes-nodes-cadvisor", "kubernetes-service-endpoints",
      "kubernetes-service-endpoints-slow", "prometheus-pushgateway", "kubernetes-services", "kubernetes-pods", "kubernetes-pods-slow",
    ] : name => { enabled = false } }

    serverFiles = {
      "alerting_rules.yml" = yamldecode(local.alerts)
      "prometheus.yml" = {
        # The rules rely on the job names "api" and "worker".
        scrape_configs = [for process in ["api", "worker"] : {
          job_name = process
          dns_sd_configs = [{
            names            = ["${helm_release.app.name}-${process}-metrics.${helm_release.app.namespace}.svc.cluster.local"]
            type             = "A"
            port             = 9464
            refresh_interval = "15s"
          }]
        }]
      }
    }
  })]
}

resource "random_password" "grafana" {
  length  = 32
  special = false
}

resource "kubernetes_secret_v1" "grafana" {
  metadata {
    name      = "grafana-admin"
    namespace = kubernetes_namespace_v1.this["ops"].metadata[0].name
  }

  data = {
    admin-user     = "admin"
    admin-password = random_password.grafana.result
  }
}

resource "kubernetes_config_map_v1" "dashboards" {
  metadata {
    name      = "grafana-dashboards"
    namespace = kubernetes_namespace_v1.this["ops"].metadata[0].name
  }

  data = {
    for name in fileset("${local.observability}/grafana/dashboards", "*.json") : name => file("${local.observability}/grafana/dashboards/${name}")
  }
}

resource "helm_release" "grafana" {
  name      = "grafana"
  namespace = kubernetes_namespace_v1.this["ops"].metadata[0].name
  # The chart moved here from grafana.github.io, where it is no longer updated.
  repository  = "https://grafana-community.github.io/helm-charts"
  chart       = "grafana"
  version     = "15.5.4"
  max_history = 5
  timeout     = 600

  values = [yamlencode({
    admin                        = { existingSecret = kubernetes_secret_v1.grafana.metadata[0].name }
    rbac                         = { create = false }
    automountServiceAccountToken = false
    enableServiceLinks           = false
    testFramework                = { enabled = false }

    datasources        = { "prometheus.yml" = yamldecode(file("${local.observability}/grafana/provisioning/datasources/prometheus.yml")) }
    dashboardProviders = { "tahaqquq.yml" = yamldecode(file("${local.observability}/grafana/provisioning/dashboards/tahaqquq.yml")) }
    extraConfigmapMounts = [{
      name      = "dashboards"
      configMap = kubernetes_config_map_v1.dashboards.metadata[0].name
      mountPath = "/etc/grafana/dashboards"
      readOnly  = true
    }]

    "grafana.ini" = {
      dashboards = { default_home_dashboard_path = "/etc/grafana/dashboards/overview.json" }
      # No usage reports or update checks.
      analytics = { reporting_enabled = false, check_for_updates = false, check_for_plugin_updates = false }
      news      = { news_feed_enabled = false }
    }

    resources = {
      requests = { cpu = "50m", memory = "192Mi" }
      limits   = { memory = "512Mi" }
    }
  })]
}

locals {
  # Who may open a connection to which pod in the ops namespace. Everything else is refused.
  ops_ingress = {
    prometheus = { port = 9090, from = ["grafana"] }
    grafana    = { port = 3000, from = [] }
  }
}

resource "kubernetes_network_policy_v1" "ops" {
  for_each = local.ops_ingress

  metadata {
    name      = each.key
    namespace = kubernetes_namespace_v1.this["ops"].metadata[0].name
  }

  spec {
    pod_selector {
      match_labels = { "app.kubernetes.io/name" = each.key }
    }
    policy_types = ["Ingress"]

    dynamic "ingress" {
      for_each = each.value.from
      content {
        from {
          pod_selector {
            match_labels = { "app.kubernetes.io/name" = ingress.value }
          }
        }
        ports {
          port     = each.value.port
          protocol = "TCP"
        }
      }
    }
  }
}
