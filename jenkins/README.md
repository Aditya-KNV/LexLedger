# Jenkins setup

Jenkins runs outside the cluster, on the same Linux (or WSL2) host as Docker and minikube,
with **one executor**. Run `ansible-playbook` first: it installs the tools into
`~/.local/bin` and creates the secrets in `~/.lexledger`.

## Scripted setup

If Jenkins is already installed as a system service with the plugins below, this does
steps 1, 3, 4 and 5 (it restarts Jenkins and is safe to re-run):

```bash
sudo bash scripts/jenkins_setup.sh
```

It keeps the `jenkins` user, copies the tools to `/usr/local/bin` and reads the corpus from
`.corpus-repo` in this checkout. The manual steps follow.

## 1. The Jenkins user

The account running Jenkins needs:

- membership of the `docker` group;
- `kubectl`, `helm`, `cosign`, `trivy` and `syft` on `PATH` (the pipelines add
  `$HOME/.local/bin`, so run Ansible as that user, or copy the binaries);
- Python 3.11+ with `venv`, Maven 3.8+ and JDK 21;
- a kubeconfig for the minikube cluster.

The simplest laptop arrangement is to run Jenkins as your own user.

Allow about 1 GB of free disk for the Trivy vulnerability database, which is downloaded on
first use. For an offline demonstration, run one scan beforehand and set
`TRIVY_SKIP_DB_UPDATE=true`.

## 2. Plugins

Install the plugins listed in [plugins.txt](plugins.txt).

## 3. Shared library

*Manage Jenkins > System > Global Trusted Pipeline Libraries*:

| Field | Value |
|---|---|
| Name | `lexledger` |
| Default version | `main` |
| Retrieval | Modern SCM, Git, the code repository URL |
| Library path | `jenkins/shared-library` |

## 4. Credentials

| ID | Kind | Value |
|---|---|---|
| `cosign-private-key` | Secret file | `~/.lexledger/cosign.key` |
| `cosign-public-key` | Secret file | `~/.lexledger/cosign.pub` |
| `cosign-password` | Secret text | the Cosign key password (may be empty) |
| `lexledger-user-password` | Secret text | `USER_PASSWORD` from `~/.lexledger/secrets.env` |
| `lexledger-pipeline-password` | Secret text | `PIPELINE_PASSWORD` from the same file |
| `dockerhub` | Username with password | Docker Hub user and access token (Docker Hub only) |

The setup script copies an existing `dockerhub-credentials` or `dockerhub-creds` login to
`dockerhub`. Images pushed to Docker Hub must be public: the chart sets no image pull
secret. The first build after changing the registry or account rebuilds every service.

## 5. Jobs

| Job | Type | Script path | SCM |
|---|---|---|---|
| `lexledger-app` | Pipeline from SCM | `Jenkinsfile` | code repository |
| `lexledger-knowledge` | Pipeline from SCM | `jenkins/Jenkinsfile.knowledge` | code repository, parameter `CORPUS_URL` |

For the knowledge job, also trigger on the corpus repository: add its webhook, or rely on
Poll SCM. Jenkins learns the triggers and parameters after the first manual run. A
triggered build releases the newest `v*` tag reachable from `CORPUS_BRANCH`; pushing only a
tag does not trigger it. To release a tag from another branch (such as `v2025.1` on
`demo/amendment`), run *Build with Parameters* with `CORPUS_TAG`.

## 6. Triggers and email

- GitHub webhook: `https://<tunnel-or-host>/github-webhook/` (content type
  `application/json`, event *push*). Set *Jenkins URL* (*Manage Jenkins > System*) to the
  same public address, and give the webhook a secret that is also added under *GitHub >
  Shared secrets*, so Jenkins accepts only GitHub's requests. A `localhost` URL cannot
  receive webhooks. If GitHub cannot reach the laptop, nothing needs changing: Poll SCM runs
  every two minutes.
- Set the global environment variable `NOTIFY_EMAIL` and configure *Extended E-mail
  Notification* with your SMTP server. Without it the pipelines skip email.
