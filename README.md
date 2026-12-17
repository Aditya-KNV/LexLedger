# LexLedger

Retrieval-augmented question answering over versioned legal and financial regulatory text:
six microservices, a thin web UI and one PostgreSQL database with pgvector, delivered by
two Jenkins pipelines to a local Kubernetes cluster.

- **CI/CD for knowledge**: a corpus change is indexed incrementally, checked by an
  evaluation gate, and published only if it passes.
- **Time-travel queries**: ask the same question as of any published corpus tag.
- **Verifiable answers**: every answer has a signed receipt in a hash-chained audit log,
  re-checked against the corpus repository.
- **Secured delivery**: SBOM, vulnerability gate and Cosign signature for every image;
  the deploy step refuses unsigned images.
- **Offline by default**: answers are extractive and need no language model..

> The bundled corpus is **fictional**, written for demonstration. Nothing here is law or
> legal advice.

## Quick start (Docker Compose)

Needs Docker with Compose, Python 3.11+, Git, and about 3 GB of free memory and 8 GB of
free disk. On Windows, run these inside WSL2. The disk used by WSL2 and Docker grows on the
Windows drive and does not shrink by itself..

```bash
python3 scripts/dev_secrets.py              # random secrets into .env
python3 corpus-seed/build.py .corpus-repo   # the corpus repository, with tags
docker compose up -d --build --wait

python3 scripts/corpus_release.py --tag v2024.1
python3 scripts/corpus_release.py --tag v2024.2
python3 scripts/smoke_test.py --require-corpus
```

Open <http://localhost:8088> and sign in as `user` or `reviewer`; the passwords are in
`.env`. Add `--profile monitoring` to the Compose command for Prometheus and Grafana
(<http://localhost:3030>, user `admin`, `GRAFANA_PASSWORD`).

## Kubernetes (minikube)

```bash
cd deploy/ansible
ansible-playbook -i inventory.ini site.yml                 # 16 GB machine
ansible-playbook -i inventory.ini site.yml -e lite=true    # 8 GB machine
```

The playbook installs pinned tools, starts minikube, creates secrets and a signing key in
`~/.lexledger`, builds and signs the images, and deploys both Helm charts. Running it again
changes nothing. Stop the Compose stack first.

```bash
kubectl -n lexledger port-forward svc/web-ui 8088:8080
kubectl -n lexledger port-forward svc/grafana 3030:3000
export LEXLEDGER_URL=http://localhost:8088
set -a; . ~/.lexledger/secrets.env; set +a
python3 scripts/corpus_release.py --tag v2024.1
```

Notes:

- `minikube_memory` applies only when a cluster is created. To resize an existing cluster
  run `minikube delete` first (this removes everything in it)..
- On Windows drives Ansible ignores `ansible.cfg`, hence the explicit `-i`.

Then set up Jenkins: [jenkins/README.md](jenkins/README.md).

## Tests

```bash
bash scripts/ci/test.sh   # lint, Python and Java tests against a disposable PostgreSQL
```

| Layer | What is covered |
|---|---|
| Unit | pytest and JUnit 5 per service |
| Contract | each service against `contracts/openapi/` |
| Property | duplicated and reordered job deliveries converge to one state (Hypothesis) |
| Integration | version lifecycle, temporal search, audit chain concurrency and tampering |
| Corpus gate | golden questions plus temporal, repeal, sector and citation checks |
| Smoke | login, cited question and receipt verification after each deploy |

## Layout

| Path | Contents |
|---|---|
| `services/` | `gateway-auth`, `review-audit` (Spring Boot); `ingestion-service`, `embedding-service`, `retrieval-service`, `orchestrator-verifier` (FastAPI) |
| `libs/py-common/` | logging, metrics, database access and SQL migrations |
| `web-ui/` | static pages served by nginx |
| `corpus-seed/` | generator of the corpus repository |
| `eval/` | golden questions and the evaluation gate |
| `scripts/` | release, smoke, load, demo and pipeline scripts |
| `docker/` | the Java and Python Dockerfile templates |
| `deploy/` | Helm charts, Ansible roles, Kyverno policy |
| `Jenkinsfile`, `jenkins/` | application and knowledge pipelines, shared library |
| `docs/` | [architecture](docs/architecture.md), [demo script](docs/demo.md), [decision records](docs/adr/) |

## Optional hosted model

Set `ANSWER_MODE=claude` and `ANTHROPIC_API_KEY` in `.env` (or add the key to the
Kubernetes secret and set `answerMode: claude`). Questions and retrieved passages are then
sent to the Claude API, which costs money. On any error or timeout the service falls back
to the extractive answer. Claims that fail verification are dropped in both modes.

## Known limitations

- The claim check is lexical: it catches invented citations and altered numbers, not every
  misreading of a passage.
- Extractive answers quote sentences; they do not reason over them. The relevance
  threshold is calibrated for the bundled embedding model.
- The audit log is tamper-evident, not tamper-proof. Push the `audit-head/*` tags to a
  remote to keep anchors off the host.
- One PostgreSQL instance, one gateway replica (rate limits are in memory).
- Traffic inside the cluster is plain HTTP and identity headers are trusted there. Enable
  `networkPolicy` with an enforcing network plugin.
- Receipts are verified against the corpus copy mounted into `review-audit`; without it the
  verdict is `INCONCLUSIVE`.
