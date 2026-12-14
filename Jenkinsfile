// Application pipeline: checkout, test, scan, build, scan image, push and sign, verify and
// deploy, smoke test, notify. Only services whose files changed are rebuilt.
// Setup (credentials, shared library, tools) is described in jenkins/README.md.
@Library('lexledger') _

pipeline {
    agent any

    options {
        disableConcurrentBuilds()
        timeout(time: 60, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }

    triggers {
        githubPush()
        pollSCM('H/2 * * * *') // fallback when GitHub cannot reach this machine
    }

    parameters {
        choice(name: 'REGISTRY', choices: ['dockerhub', 'local'],
               description: 'local = minikube registry add-on (works offline)')
        string(name: 'DOCKERHUB_ACCOUNT', defaultValue: 'praneethem', description: 'For dockerhub only')
        booleanParam(name: 'BUILD_ALL', defaultValue: false, description: 'Rebuild every service')
        booleanParam(name: 'DEMO_VULNERABLE_DEP', defaultValue: false,
                     description: 'Include the seeded vulnerable dependency; the build fails')
    }

    environment {
        PATH = "${env.HOME}/.local/bin:${env.PATH}"
        // This Jenkins runs on an 8 GB laptop; remove on a 16 GB machine.
        VALUES_FILES = 'deploy/helm/lexledger/values-lite.yaml'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
            }
        }

        stage('Plan') {
            steps {
                script {
                    lexRegistry(params.REGISTRY, params.DOCKERHUB_ACCOUNT)
                    def base = params.BUILD_ALL ? '' : (env.GIT_PREVIOUS_SUCCESSFUL_COMMIT ?: '')
                    env.SERVICES = sh(
                        script: "bash scripts/ci/changed_services.sh '${base}'", returnStdout: true
                    ).trim()
                    echo env.SERVICES ? "Services to release:\n${env.SERVICES}" : 'No service changed'
                    sh 'rm -rf reports'
                }
            }
        }

        stage('Build and test') {
            steps {
                sh 'bash scripts/ci/test.sh'
            }
            post {
                always {
                    junit allowEmptyResults: true,
                          testResults: 'reports/pytest.xml,services/*/target/surefire-reports/*.xml'
                }
            }
        }

        stage('SBOM and dependency scan') {
            steps {
                sh "DEMO_VULNERABLE_DEP=${params.DEMO_VULNERABLE_DEP} bash scripts/ci/scan_dependencies.sh"
            }
        }

        stage('Images') {
            when { expression { env.SERVICES } }
            steps {
                script {
                    // One at a time: a laptop cannot build several images in parallel.
                    for (service in env.SERVICES.split('\n')) {
                        lexService(service)
                    }
                }
            }
        }

        stage('Verify and deploy') {
            steps {
                withCredentials([file(credentialsId: 'cosign-public-key', variable: 'COSIGN_PUB')]) {
                    sh 'bash scripts/ci/deploy.sh'
                }
            }
        }

        stage('Smoke test') {
            steps {
                withCredentials([
                    string(credentialsId: 'lexledger-user-password', variable: 'USER_PASSWORD')
                ]) {
                    sh 'bash scripts/ci/with_port_forward.sh python3 scripts/smoke_test.py'
                }
            }
        }
    }

    post {
        always {
            archiveArtifacts artifacts: 'reports/sbom/*.json,reports/digests/*',
                             allowEmptyArchive: true
            lexNotify()
        }
    }
}
