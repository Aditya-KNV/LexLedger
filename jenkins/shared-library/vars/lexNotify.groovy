// Email the build result. The recipient is the NOTIFY_EMAIL global environment variable,
// so no address is stored in the repository.
def call() {
    if (!env.NOTIFY_EMAIL) {
        echo 'NOTIFY_EMAIL is not set; skipping the email notification'
        return
    }
    def result = currentBuild.currentResult
    emailext(
        to: env.NOTIFY_EMAIL,
        subject: "${result}: ${env.JOB_NAME} #${env.BUILD_NUMBER}",
        body: "Result: ${result}\nBuild: ${env.BUILD_URL}\nCommit: ${env.GIT_COMMIT ?: 'n/a'}"
    )
}
