set -eu
chart=charts/bifurcate
d=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
helm lint "$chart" --set-string image.digest=$d
helm template demo "$chart" --set-string image.digest=$d --set persistence.enabled=true --set auth.writeTokenSecretName=demo-token | grep -q BIFURCATE_WRITE_TOKEN
for v in image.digest=bad replicaCount=2 service.type=LoadBalancer;do if helm template demo "$chart" --set image.digest=$d --set "$v" >/dev/null 2>&1; then exit 1;fi;done
echo PASS
