# Platform integration

- [At a glance](#at-a-glance)
- [OpenChoreo](#openchoreo)
- [Identity settings](#identity-settings)
- [Ownership](#ownership)
- [Plain Kubernetes](#plain-kubernetes)
- [Release evidence](#release-evidence)
- [Canary drills](#canary-drills)
- [Upgrading tool pins](#upgrading-tool-pins)

This guide is the contract between this service and the platform that runs it: what the repository
publishes, and what a platform must supply. It is written for the oss-platform internal developer
platform (OpenChoreo with Argo Rollouts, Gatekeeper and Prometheus), and the same files deploy to any
Kubernetes cluster without it.

## At a glance

| Item | Value |
|---|---|
| Port | 8080, container port `http` |
| Probes | liveness and start-up `GET /health/liveness`, readiness `GET /health` |

## OpenChoreo

## Identity settings

## Ownership

## Plain Kubernetes

## Release evidence

## Canary drills

## Upgrading tool pins

___

[Back to the README](../README.md) · [Observability](OBSERVABILITY.md)
