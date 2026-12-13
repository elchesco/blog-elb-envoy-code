#!/usr/bin/env bash
# Section "Lab en EKS". NOT TESTED: an outline of the documented order, not a
# script to run blind. Flags beyond the chart locations are in the project's
# installation.md; read it first.
#
# Requirements (compatibility.md, v1.0.0): Envoy Gateway v1.10, Gateway API
# CRDs v1.6+ (incl. ListenerSet, TCPRoute, TLSRoute, UDPRoute), Kubernetes
# 1.34-1.37, EC2 nodes in the same VPC, pod IPs routable in the VPC
# (Amazon VPC CNI; no overlay CNIs).
set -euo pipefail

# 1. Controller IAM: policy from k8s/iam-policy.json in the repo, bound to the
#    envoy-gateway ServiceAccount (IRSA shown in the AWS user guide).
eksctl create iamserviceaccount --cluster my-cluster \
  --namespace envoy-gateway-system --name envoy-gateway \
  --attach-policy-arn arn:aws:iam::111122223333:policy/ELBProxyControllerPolicy \
  --override-existing-serviceaccounts --approve

# 2. Provider chart (CRD, sidecar RBAC, optional webhook). Values: see installation.md.
helm install elb-envoy-provider \
  oci://public.ecr.aws/aws-elb-proxy/elb-envoy-remote-infra-provider-chart \
  --namespace envoy-gateway-system

# 3. Envoy Gateway as a remote provider. For an EXISTING in-cluster install,
#    follow the project's migration guide instead of switching it to remote.
helm install eg oci://docker.io/envoyproxy/gateway-helm --version v1.10.0 \
  --namespace envoy-gateway-system -f envoy-gateway-values.yaml

# 4. Resources.
kubectl apply -f 01-envoyproxy-gatewayclass.yaml -f 02-gateway-httproute.yaml
PROXY_ROLE_ARN=arn:aws:iam::111122223333:role/my-proxy-role envsubst < 03-elbproxyconfiguration.yaml | kubectl apply -f -
kubectl -n echo get gateway echo-gateway -o jsonpath='{.status.addresses[0].value}'
