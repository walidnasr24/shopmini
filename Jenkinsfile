// ShopMini CI/CD pipeline
// Checkout -> Validate -> Build -> Code checks -> Integration tests -> (Push) -> (Deploy to EC2)

pipeline {
    agent any

    parameters {
        string(name: 'DOCKERHUB_USER', defaultValue: 'shopmini', description: 'Docker Hub username (used to name the images)')
        booleanParam(name: 'PUSH_IMAGES', defaultValue: false, description: 'Push the images to Docker Hub (needs the "dockerhub" credential)')
        booleanParam(name: 'DEPLOY_EC2', defaultValue: false, description: 'Deploy to the EC2 server over SSH (needs the "ec2-ssh-key" credential)')
        string(name: 'EC2_HOST', defaultValue: '', description: 'Public IP or DNS name of the EC2 instance')
    }

    triggers {
        // Jenkins runs locally, so GitHub cannot call a webhook: check the repo every 2 minutes instead
        pollSCM('H/2 * * * *')
    }

    options {
        timeout(time: 20, unit: 'MINUTES')
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '10'))
    }

    environment {
        TAG        = "${env.BUILD_NUMBER}"
        IMG_PREFIX = "${params.DOCKERHUB_USER}/shopmini"
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                sh 'git log -1 --oneline'
            }
        }

        stage('Validate config') {
            steps {
                // Checks docker-compose.yml syntax with the example variables
                sh 'docker compose --env-file .env.example config -q'
                echo 'docker-compose.yml is valid'
            }
        }

        stage('Build images') {
            steps {
                sh '''
                    for svc in users-service orders-service frontend; do
                        echo "==> Building $svc"
                        docker build -t "${IMG_PREFIX}-${svc}:${TAG}" -t "${IMG_PREFIX}-${svc}:latest" "$svc"
                    done
                '''
            }
        }

        stage('Code checks') {
            steps {
                // Python syntax check inside the images that were just built
                sh '''
                    for svc in users-service orders-service; do
                        docker run --rm "${IMG_PREFIX}-${svc}:${TAG}" python -m py_compile main.py
                        echo "$svc: Python syntax OK"
                    done
                '''
            }
        }

        stage('Integration tests') {
            steps {
                sh 'bash scripts/ci-integration-test.sh'
            }
        }

        stage('Push images') {
            when { expression { params.PUSH_IMAGES } }
            steps {
                withCredentials([usernamePassword(credentialsId: 'dockerhub',
                                                  usernameVariable: 'DH_USER',
                                                  passwordVariable: 'DH_TOKEN')]) {
                    sh '''
                        echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
                        for svc in users-service orders-service frontend; do
                            docker push "${IMG_PREFIX}-${svc}:${TAG}"
                            docker push "${IMG_PREFIX}-${svc}:latest"
                        done
                        docker logout
                    '''
                }
            }
        }

        stage('Deploy to EC2') {
            when { expression { params.DEPLOY_EC2 && params.EC2_HOST } }
            steps {
                withCredentials([sshUserPrivateKey(credentialsId: 'ec2-ssh-key',
                                                   keyFileVariable: 'SSH_KEY',
                                                   usernameVariable: 'SSH_USER')]) {
                    sh '''
                        ssh -i "$SSH_KEY" -o StrictHostKeyChecking=accept-new "$SSH_USER@${EC2_HOST}" \
                          "cd ~/shopmini && git pull && docker compose up -d --build && docker compose ps"
                    '''
                }
            }
        }
    }

    post {
        success {
            echo "Build #${env.BUILD_NUMBER} OK: images tagged ${env.TAG}"
        }
        failure {
            echo "Build #${env.BUILD_NUMBER} FAILED: check the stage marked in red"
        }
        always {
            // Remove dangling images so the disk does not fill up
            sh 'docker image prune -f || true'
        }
    }
}
