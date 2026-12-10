// Choose the registry. Falls back to the local registry when Docker Hub is unreachable.
def call(String choice, String account) {
    def hub = choice == 'dockerhub'
    if (hub && !account) {
        error 'DOCKERHUB_ACCOUNT is required for the dockerhub registry'
    }
    if (hub && sh(script: 'curl -sS -m 10 -o /dev/null https://registry-1.docker.io/v2/',
                  returnStatus: true) != 0) {
        unstable 'Docker Hub is unreachable; using the local registry'
        hub = false
    }
    if (hub) {
        // Images are docker.io/<account>/<service>.
        env.PUSH_REGISTRY = 'docker.io'
        env.PULL_REGISTRY = 'docker.io'
        env.IMAGE_PREFIX = account
        env.REGISTRY_CREDENTIALS = 'dockerhub'
    } else {
        // The registry add-on is published on a random host port by the docker driver.
        def mapping = sh(script: 'docker port minikube 5000/tcp | head -n1',
                         returnStdout: true).trim()
        env.PUSH_REGISTRY = "localhost:${mapping.tokenize(':').last()}"
        env.PULL_REGISTRY = 'localhost:5000'
        env.IMAGE_PREFIX = 'lexledger'
        env.REGISTRY_CREDENTIALS = ''
    }
}
