# Bifurcate experimental chart

Run locally with an explicitly verified image digest from a build that includes the fail-closed write middleware. The chart does not publish an image, grant Cube permissions or create ingress.

    helm template demo . --set-string image.digest="$VERIFIED_DIGEST"

The service is internal and single-writer. Without a token every mutation returns 503. In a private test namespace set auth.writeTokenSecretName to an existing Secret holding a nonempty token key. Use a trusted gateway to supply authorization and tenant context. Do not expose the shared token or trust tenant headers from clients. Persistence uses an optional existing claim or a new PVC.

Before any Artifact Hub registration verify the OCI chart location, provenance, image digest and license. Publishing and registration remain separate operations.
