# Live demo script (minikube)

## Before the viva

```bash
minikube start
kubectl -n lexledger get pods
kubectl -n lexledger port-forward svc/web-ui 8088:8080 &
kubectl -n lexledger port-forward svc/grafana 3030:3000 &
export LEXLEDGER_URL=http://localhost:8088
set -a; . ~/.lexledger/secrets.env; set +a
export PUSH_REGISTRY="localhost:$(docker port minikube 5000/tcp | head -n1 | cut -d: -f2)"
export COSIGN_PUB=~/.lexledger/cosign.pub
python3 scripts/smoke_test.py --require-corpus   # the pre-demo health check
```

Start from corpus `v2024.2` (release `v2024.1`, then `v2024.2`). A published tag cannot be
published again; to rehearse from scratch delete the database volume.

## Steps

| # | Show | How |
|---|---|---|
| 1 | Healthy cluster | `kubectl -n lexledger get pods,hpa`; Grafana dashboard *LexLedger*, logs panel |
| 2 | Code change to cluster | push a visible change in `web-ui/public/index.html`; watch Jenkins; keep refreshing the UI during the rolling update |
| 3 | Cited, verifiable answer | UI: "How long must a controller retain access logs?" then *Verify receipt* |
| 4 | Knowledge release | `python3 scripts/corpus_release.py --tag v2025.1`, or *Build with Parameters* on `lexledger-knowledge` with `CORPUS_TAG=v2025.1` (the tag is on `demo/amendment`, so a build that follows `main` with an empty tag releases `v2024.2`): one changed file. Ask "When must a data breach be notified?" as of `v2024.2` and `v2025.1` (72 h, 48 h) |
| 5 | Bad amendment blocked | `python3 scripts/corpus_release.py --tag v2025.2-bad`: the gate fails, `v2025.1` stays live |
| 6 | Supply chain | `bash scripts/demo/unsigned_image.sh` (refused); run the Jenkins job with `DEMO_VULNERABLE_DEP` (fails at the dependency scan) |
| 7 | Tampering | `bash scripts/demo/tamper_audit.sh tamper k8s`, verify the receipt (`INVALID`), then `restore k8s` |
| 8 | Resilience | `python3 scripts/load.py --seconds 180` and watch the replicas panel; `kubectl -n lexledger delete pod -l app.kubernetes.io/name=retrieval-service`; model outage below |
| 9 | Idempotent IaC | `cd deploy/ansible && ansible-playbook -i inventory.ini site.yml`: `changed=0` |

Model outage (step 8): turn the hosted model on with an unusable key, ask a question, and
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

## Backup

Record one full run beforehand. If memory is short, close the Compose stack and use the
lite profile.
