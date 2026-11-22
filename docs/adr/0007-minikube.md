# 7. minikube as the cluster

Status: accepted

## Context

The course needs real Kubernetes objects on a laptop.

## Decision

minikube with the docker driver and the ingress, metrics-server and registry add-ons.

## Consequences

Simple and offline. A single node means no real high availability. The ingress add-on is based on ingress-nginx, whose upstream project has been retired; a Gateway API controller is the successor for real deployments.
