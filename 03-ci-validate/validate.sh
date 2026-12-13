#!/usr/bin/env bash
# Section "Romperlo a propósito": validate a bootstrap in two layers before
# sending it to ELB for Envoy.
#   1. Envoy's own schema check, same version the proxy runs (1.40): catches
#      typos with a message that names the field (the service's does not).
#   2. Service-specific restrictions that Envoy upstream accepts but
#      ELB for Envoy rejects (from the user guide's "Unsupported features").
#
#   ./validate.sh config.yaml
set -euo pipefail
CFG=${1:?config file}
ENVOY_IMAGE=${ENVOY_IMAGE:-envoyproxy/envoy:v1.40-latest}

echo "== envoy --mode validate ($ENVOY_IMAGE)"
docker run --rm -v "$(cd "$(dirname "$CFG")" && pwd)":/cfg:ro "$ENVOY_IMAGE" \
  --mode validate -c "/cfg/$(basename "$CFG")" 2>&1 | grep -E 'OK$|critical' 

echo "== ELB for Envoy restrictions"
fail=0
check() {
  if grep -nE "$1" "$CFG"; then echo "  -> not supported: $2"; fail=1; fi
}
check 'envoy\.access_loggers\.(file|stdout|stderr)' "file/stdout/stderr access loggers (use open_telemetry, http_grpc, tcp_grpc or fluentd)"
check 'access_log_path' "admin.access_log_path"
check 'dynamic_modules' "Envoy dynamic modules"
check 'network_namespace_filepath|upstream_bind_override\.network_namespace' "network namespace fields"
check 'runtime: *"?envoy\.wasm\.runtime\.(wamr|wasmtime|null)' "non-V8 Wasm runtimes"
if [ "$(wc -c < "$CFG")" -gt 131072 ]; then echo "  -> config file over 128 KB"; fail=1; fi
[ "$fail" = 0 ] && echo "OK" || exit 1
