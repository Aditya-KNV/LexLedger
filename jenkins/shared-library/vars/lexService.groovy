// Release one service: build, SBOM and scan, push and sign. Adding a service to the
// pipeline needs only its name in scripts/ci/lib.sh.
def call(String service) {
    stage("${service}: build") {
        sh "bash scripts/ci/build_image.sh ${service}"
    }
    stage("${service}: SBOM and image scan") {
        sh "bash scripts/ci/scan_image.sh ${service}"
    }
    stage("${service}: push and sign") {
        withCredentials([
            file(credentialsId: 'cosign-private-key', variable: 'COSIGN_KEY'),
            string(credentialsId: 'cosign-password', variable: 'COSIGN_PASSWORD')
        ]) {
            if (env.REGISTRY_CREDENTIALS) {
                withCredentials([usernamePassword(credentialsId: env.REGISTRY_CREDENTIALS,
                        usernameVariable: 'REGISTRY_USER', passwordVariable: 'REGISTRY_TOKEN')]) {
                    // Single quotes: the shell expands the secret, so Groovy never sees it.
                    sh 'echo "$REGISTRY_TOKEN" | docker login -u "$REGISTRY_USER" --password-stdin'
                }
            }
            sh "bash scripts/ci/push_and_sign.sh ${service}"
        }
    }
}
