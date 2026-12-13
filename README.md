# Código del post: ELB for Envoy

Archivos del post *ELB for Envoy: ¿por fin un ingress administrado para EKS que no te obliga a renunciar a Envoy?*

 
## Carpetas

| Carpeta | Sección del post | Contenido | ¿Probado? |
|---|---|---|---|
| `00-network/` | Red y rol | `lab-network.yaml`: VPC desechable con 2 subnets en AZs distintas, security group a una sola IP, rol del proxy | Sí |
| `01-envoy-config/` | La configuración; Romperlo a propósito | `config-v1.yaml`, `config-v2.yaml` (aceptadas); `bad-unknown-field.yaml`, `bad-file-logger.yaml` (rotas a propósito) | Sí |
| `02-lab/` | Lab completo | `lab.py` (crea, prueba, actualiza con tráfico, rompe y borra); `lab-output.jsonl` (salida de la corrida del post) | Sí |
| `03-ci-validate/` | Romperlo a propósito | `validate.sh`: `envoy --mode validate` 1.40 + chequeo de las restricciones propias del servicio | Sí, contra los cuatro archivos de `01-` |
| `04-eks-gateway-api/` | Lab en EKS | Values de Envoy Gateway, `EnvoyProxy` + `GatewayClass`, `Gateway` + `HTTPRoute`, `ELBProxyConfiguration`, `install-outline.sh` | **No.** Tomados de la documentación del proyecto (Apache-2.0) |

## Correr el lab

```bash
aws cloudformation create-stack --stack-name elb-envoy-lab \
  --template-body file://00-network/lab-network.yaml \
  --parameters ParameterKey=MyIp,ParameterValue=$(curl -s https://checkip.amazonaws.com)/32 \
  --capabilities CAPABILITY_IAM
aws cloudformation wait stack-create-complete --stack-name elb-envoy-lab

cd 01-envoy-config && python ../02-lab/lab.py elb-envoy-lab   # lee los YAML del directorio actual

# limpieza: el script borra el proxy; el log group y el stack, a mano
aws logs delete-log-group --log-group-name /aws/elb-proxy/blog-elb-envoy-lab
aws cloudformation delete-stack --stack-name elb-envoy-lab
```

Duración: unos 8 minutos con el proxy vivo. Costo: menos de $0.10 USD.

 
