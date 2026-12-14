#!/usr/bin/env bash
# Configure an existing Jenkins service (running as the "jenkins" user) for LexLedger:
# tools, cluster access, corpus access, credentials, shared library and both jobs.
# Run ansible-playbook first. Safe to re-run. It restarts Jenkins.
#
#   sudo bash scripts/jenkins_setup.sh
#   sudo NOTIFY_EMAIL=you@example.com bash scripts/jenkins_setup.sh
set -euo pipefail

[[ $EUID -eq 0 && -n "${SUDO_USER:-}" ]] || { echo "run with sudo from your own account" >&2; exit 2; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USER_HOME="$(getent passwd "$SUDO_USER" | cut -d: -f6)"
JENKINS_HOME="$(getent passwd jenkins | cut -d: -f6)"
STATE="$USER_HOME/.lexledger"
CODE_URL="${CODE_URL:-https://github.com/Aditya-KNV/LexLedger.git}"
CORPUS="$ROOT/.corpus-repo"
STAGE="$JENKINS_HOME/lexledger-setup"

for file in "$STATE/secrets.env" "$STATE/cosign.key" "$STATE/cosign.pub" \
    "$USER_HOME/.minikube/profiles/minikube/client.key" "$CORPUS/.git"; do
    [[ -e "$file" ]] || { echo "missing $file; run ansible-playbook first" >&2; exit 1; }
done

echo "== tools: copy into /usr/local/bin, where the jenkins user can run them"
for tool in kubectl helm cosign trivy syft; do
    install -m 0755 "$USER_HOME/.local/bin/$tool" "/usr/local/bin/$tool"
done
usermod -aG docker jenkins

echo "== cluster access"
# The node's own address, not the forwarded localhost port, which changes on every start.
node_ip="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["Nodes"][0]["IP"])' \
    "$USER_HOME/.minikube/profiles/minikube/config.json")"
kube="$(mktemp)"
trap 'rm -f "$kube"' EXIT
export KUBECONFIG="$kube"
kubectl config set-cluster minikube --server="https://${node_ip:-192.168.49.2}:8443" \
    --certificate-authority="$USER_HOME/.minikube/ca.crt" --embed-certs=true >/dev/null
kubectl config set-credentials minikube --embed-certs=true \
    --client-certificate="$USER_HOME/.minikube/profiles/minikube/client.crt" \
    --client-key="$USER_HOME/.minikube/profiles/minikube/client.key" >/dev/null
kubectl config set-context minikube --cluster=minikube --user=minikube >/dev/null
kubectl config use-context minikube >/dev/null
unset KUBECONFIG
install -d -m 0700 -o jenkins -g jenkins "$JENKINS_HOME/.kube"
install -m 0600 -o jenkins -g jenkins "$kube" "$JENKINS_HOME/.kube/config"

echo "== corpus repository access"
as_jenkins() { (cd /tmp && sudo -u jenkins -H "$@"); }
for dir in "$CORPUS" "$CORPUS/.git"; do
    as_jenkins git config --global --get-all safe.directory 2>/dev/null | grep -qxF "$dir" ||
        as_jenkins git config --global --add safe.directory "$dir"
done
as_jenkins git ls-remote "file://$CORPUS" HEAD >/dev/null

# Git refuses local-path checkouts in Jenkins unless this is set.
install -d /etc/systemd/system/jenkins.service.d
cat >/etc/systemd/system/jenkins.service.d/lexledger.conf <<'EOF'
[Service]
Environment="JAVA_OPTS=-Djava.awt.headless=true -Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true"
EOF

echo "== Jenkins configuration"
# Secret values are staged for one start-up only and removed by the init script.
install -d -m 0700 -o jenkins -g jenkins "$STAGE"
put() { install -m 0600 -o jenkins -g jenkins /dev/null "$STAGE/$1" && cat >"$STAGE/$1"; }
secret() { sed -n "s/^$1=//p" "$STATE/secrets.env" | tr -d '\r\n'; }
put cosign.key <"$STATE/cosign.key"
put cosign.pub <"$STATE/cosign.pub"
printf '%s' "${COSIGN_PASSWORD:-}" | put cosign-password
secret USER_PASSWORD | put user-password
secret PIPELINE_PASSWORD | put pipeline-password
printf '%s' "$CODE_URL" | put code-url
printf '%s' "file://$CORPUS" | put corpus-url
printf '%s' "${NOTIFY_EMAIL:-}" | put notify-email

install -d -o jenkins -g jenkins "$JENKINS_HOME/init.groovy.d"
cat >"$JENKINS_HOME/init.groovy.d/lexledger.groovy" <<'GROOVY'
import com.cloudbees.plugins.credentials.CredentialsScope
import com.cloudbees.plugins.credentials.SecretBytes
import com.cloudbees.plugins.credentials.SystemCredentialsProvider
import com.cloudbees.plugins.credentials.domains.Domain
import com.cloudbees.plugins.credentials.impl.UsernamePasswordCredentialsImpl
import hudson.plugins.git.BranchSpec
import hudson.plugins.git.GitSCM
import hudson.plugins.git.UserRemoteConfig
import hudson.slaves.EnvironmentVariablesNodeProperty
import hudson.util.Secret
import jenkins.model.Jenkins
import jenkins.plugins.git.GitSCMSource
import jenkins.plugins.git.traits.BranchDiscoveryTrait
import org.jenkinsci.plugins.plaincredentials.impl.FileCredentialsImpl
import org.jenkinsci.plugins.plaincredentials.impl.StringCredentialsImpl
import org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition
import org.jenkinsci.plugins.workflow.job.WorkflowJob
import org.jenkinsci.plugins.workflow.libs.GlobalLibraries
import org.jenkinsci.plugins.workflow.libs.LibraryConfiguration
import org.jenkinsci.plugins.workflow.libs.SCMSourceRetriever

def jenkins = Jenkins.get()
def stage = new File(jenkins.rootDir, 'lexledger-setup')
def read = { name -> new File(stage, name).getText('UTF-8') }

try {
    // Credentials
    def store = SystemCredentialsProvider.getInstance().getStore()
    def find = { id -> store.getCredentials(Domain.global()).find { it.id == id } }
    def save = { credential ->
        def old = find(credential.id)
        if (old) store.updateCredentials(Domain.global(), old, credential)
        else store.addCredentials(Domain.global(), credential)
    }
    ['cosign-private-key': 'cosign.key', 'cosign-public-key': 'cosign.pub'].each { id, file ->
        save(new FileCredentialsImpl(CredentialsScope.GLOBAL, id, 'LexLedger', file,
                SecretBytes.fromBytes(new File(stage, file).bytes)))
    }
    ['cosign-password': 'cosign-password', 'lexledger-user-password': 'user-password',
     'lexledger-pipeline-password': 'pipeline-password'].each { id, file ->
        save(new StringCredentialsImpl(CredentialsScope.GLOBAL, id, 'LexLedger',
                Secret.fromString(read(file))))
    }
    // The pipeline expects the ID "dockerhub"; reuse an existing Docker Hub login.
    def hub = ['dockerhub-credentials', 'dockerhub-creds'].findResult { find(it) }
    if (hub && !find('dockerhub')) {
        save(new UsernamePasswordCredentialsImpl(CredentialsScope.GLOBAL, 'dockerhub',
                'LexLedger', hub.username, hub.password.plainText))
    }

    // Shared library
    def source = new GitSCMSource(read('code-url'))
    source.traits = [new BranchDiscoveryTrait()]
    def retriever = new SCMSourceRetriever(source)
    retriever.libraryPath = 'jenkins/shared-library'
    def library = new LibraryConfiguration('lexledger', retriever)
    library.defaultVersion = 'main'
    def libraries = GlobalLibraries.get()
    libraries.libraries = libraries.libraries.findAll { it.name != 'lexledger' } + library

    // Global environment variables
    def property = jenkins.globalNodeProperties.get(EnvironmentVariablesNodeProperty)
    if (!property) {
        property = new EnvironmentVariablesNodeProperty()
        jenkins.globalNodeProperties.add(property)
    }
    property.envVars.put('LEXLEDGER_CORPUS_URL', read('corpus-url'))
    if (read('notify-email')) property.envVars.put('NOTIFY_EMAIL', read('notify-email'))

    // Jobs
    ['lexledger-app': 'Jenkinsfile',
     'lexledger-knowledge': 'jenkins/Jenkinsfile.knowledge'].each { name, script ->
        def job = jenkins.getItem(name) ?: jenkins.createProject(WorkflowJob, name)
        def scm = new GitSCM([new UserRemoteConfig(read('code-url'), null, null, null)],
                [new BranchSpec('*/main')], null, null, [])
        job.definition = new CpsScmFlowDefinition(scm, script)
        job.save()
    }

    // One build at a time: a laptop cannot run two of these.
    jenkins.numExecutors = 1
    jenkins.save()
    new File(jenkins.rootDir, 'lexledger-setup.done').text = 'ok'
    println 'LexLedger setup: done'
} finally {
    stage.deleteDir()
    new File(jenkins.rootDir, 'init.groovy.d/lexledger.groovy').delete()
}
GROOVY
chown jenkins:jenkins "$JENKINS_HOME/init.groovy.d/lexledger.groovy"
rm -f "$JENKINS_HOME/lexledger-setup.done"

echo "== restarting Jenkins"
systemctl daemon-reload
systemctl restart jenkins
for _ in $(seq 90); do
    [[ -f "$JENKINS_HOME/lexledger-setup.done" ]] && break
    sleep 2
done
if [[ ! -f "$JENKINS_HOME/lexledger-setup.done" ]]; then
    echo "setup did not finish; see: journalctl -u jenkins -n 80" >&2
    exit 1
fi
echo "Jenkins is configured: jobs lexledger-app and lexledger-knowledge"
