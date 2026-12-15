# Live demo script (minikube, Docker Hub)

Current state of the cluster: images are on Docker Hub (`docker.io/praneethem/*`), corpus
`v2024.1`, `v2024.2` and `v2025.1` are published (`v2025.1` is live) and `v2025.2-bad` was
rejected by the gate. Do not delete the database volume: receipts are anchored in
`audit-head/*` tags, and a fresh database would make old receipts verify as `INVALID`.

## Before the viva

```bash
minikube start
kubectl -n lexledger get pods
kubectl -n lexledger port-forward svc/web-ui 8088:8080 &
kubectl -n lexledger port-forward svc/grafana 3030:3000 &
export LEXLEDGER_URL=http://localhost:8088
set -a; . ~/.lexledger/secrets.env; set +a
export COSIGN_PUB=~/.lexledger/cosign.pub
export PUSH_REGISTRY=docker.io PULL_REGISTRY=docker.io IMAGE_PREFIX=praneethem
python3 scripts/smoke_test.py --require-corpus   # the pre-demo health check
```

Also check: Jenkins is running, the job `lexledger-app` has *Build with Parameters* showing
`REGISTRY=dockerhub`, `DEMO_VULNERABLE_DEP` and `BUILD_ALL` unticked, and you are logged in to
Docker Hub (`docker login`).

## Steps

| # | Show | How |
|---|---|---|
| 1 | Healthy cluster | `kubectl -n lexledger get pods,hpa`; Grafana dashboard *LexLedger*, logs panel |
| 2 | Code change to cluster | change the subtitle in `web-ui/public/index.html`, commit and push; Jenkins starts by itself (GitHub webhook, Poll SCM as fallback), rebuilds only `web-ui`, pushes and signs it on Docker Hub, verifies all seven images and deploys; refresh the UI (about 6 minutes) |
| 3 | Cited, verifiable answer | UI: "How long must a controller retain access logs?" then *Verify receipt* |
| 4 | Time travel | ask "When must a data breach be notified?" as of `v2024.2` (72 h) and `v2025.1` (48 h). Both are already published; do not release them again |
| 5 | Bad amendment blocked | `python3 scripts/corpus_release.py --tag v2025.2-bad`: the gate fails (recall 0.80), `v2025.1` stays live. Safe to repeat |
| 6 | Unsigned image refused | `bash scripts/demo/unsigned_image.sh 2>&1 \| grep -E 'verified\|REFUSED\|expected'`: six images verified, `web-ui` refused, nothing deployed |
| 7 | Vulnerable dependency blocked | Jenkins: *Build with Parameters*, tick `DEMO_VULNERABLE_DEP`: the build stops at *SBOM and dependency scan* with two critical PyYAML findings, and Images, Verify and deploy and Smoke test are skipped. **Untick it afterwards.** Build #17 is the recorded run |
| 8 | Tampering | `bash scripts/demo/tamper_audit.sh tamper k8s`, verify the receipt (`INVALID`), then `bash scripts/demo/tamper_audit.sh restore k8s` |
| 9 | Autoscaling and resilience | `python3 scripts/load.py --seconds 180` and watch the replicas panel (1 to 2 and back); `kubectl -n lexledger delete pod -l app.kubernetes.io/name=retrieval-service`; model outage below |
| 10 | Idempotent IaC | `cd deploy/ansible && ansible-playbook -i inventory.ini site.yml -e lite=true`: `changed=0` (the environment variables above must be exported) |

The knowledge pipeline can also be shown: Jenkins job `lexledger-knowledge`, *Build with
Parameters*, `CORPUS_TAG` set to an already published tag only if a re-run is wanted; a new
tag is needed for a real release.

Model outage (step 9): turn the hosted model on with an unusable key, ask a question, and
point out `mode: extractive-fallback`.

```bash
kubectl -n lexledger patch secret lexledger-secrets \
  -p '{"stringData":{"ANTHROPIC_API_KEY":"invalid-for-demo"}}'
kubectl -n lexledger set env deployment/orchestrator-verifier ANSWER_MODE=claude
# afterwards
kubectl -n lexledger set env deployment/orchestrator-verifier ANSWER_MODE=extractive
```

If the machine has internet access this request reaches the API and is rejected there;
without it the connection fails. Both produce the fallback.

## Things to avoid

- Do not delete the database volume or `minikube delete` before the demo.
- Do not restart Prometheus or Loki: their data is in temporary volumes and the graphs would be lost.
- Do not leave `DEMO_VULNERABLE_DEP` ticked: the next build would fail on purpose.

## Backup

Record one full run beforehand (steps 2, 3, 6, 7 and the Grafana dashboard). If memory is
short, close the Compose stack and use the lite profile.

<!-- SCM polling verification -->
