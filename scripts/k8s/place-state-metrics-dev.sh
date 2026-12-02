#!/usr/bin/env bash
# Owner-run on the dev control plane. Changes only kube-state-metrics placement.
set -euo pipefail
export KUBECONFIG=/etc/kubernetes/admin.conf

kubectl wait --for=condition=Ready node \
  -l node-role.kubernetes.io/control-plane --timeout=60s
kubectl -n monitoring get deployment monitoring-kube-state-metrics >/dev/null

# Same placement as k8s/monitoring/values-dev.yaml, without reinstalling Helm,
# reading credentials, touching PVCs or restarting Prometheus/Grafana.
kubectl -n monitoring patch deployment monitoring-kube-state-metrics \
  --type=merge -p '{"spec":{"template":{"spec":{"nodeSelector":{"node-role.kubernetes.io/control-plane":""},"tolerations":[{"key":"node-role.kubernetes.io/control-plane","operator":"Exists","effect":"NoSchedule"}]}}}}'
kubectl -n monitoring rollout status deployment/monitoring-kube-state-metrics --timeout=300s
kubectl -n monitoring get pods -l app.kubernetes.io/name=kube-state-metrics -o wide
echo 'Kubernetes state collector placement updated. Verify Prometheus scrape and Grafana values after synchronization; this does not make the monitoring stack HA.'
