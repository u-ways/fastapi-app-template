# ADR 009: Deploy with a kustomize base and an opt-in canary component

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | OpenSpec change `add-platform-integration` of the template |

## Problem Statement

The service must also run on clusters without OpenChoreo, and pass the same admission rules there as
on the oss-platform: a restricted pod profile, requests and limits, a `commit-sha` annotation equal to
the image's full SHA tag, and, in production, an Argo Rollout whose canary is judged by the same
analysis the platform runs. Plain clusters may lack Argo Rollouts or the Prometheus Operator.

## Decision

- `deploy/kubernetes/base` is a kustomize base with a ServiceAccount, a Deployment and a ClusterIP
  Service, no namespace, the image as the logical name `app-image`, and every hardening field and
  probe the platform requires.
- Two opt-in kustomize components: `monitoring` adds a PodMonitor that copies the pod label
  `rollouts-pod-template-hash`; `canary` scales the Deployment to 0 and adds a Rollout that takes its
  pod template through `workloadRef`, the platform's canary steps (25%, pause, 50%, 75%) and a
  namespaced AnalysisTemplate `success-rate` with the platform's two metrics (`canary-scraped` and
  the NaN-safe success rate), plus a name-reference configuration so prefixed overlays keep working.
- `just render-manifests sha=<40-hex>` generates an overlay in `build/render/` (image
  `<repository>:<sha>`, annotation `commit-sha: <sha>`) and builds it with a pinned kustomize image.
- `just check-manifests` renders every combination, validates them with kubeconform against
  commit-pinned schemas, unit-tests both queries with `promtool` and re-applies the admission checks.
  CI runs it in `Validate`; `just check` stays free of containers.

## Reasons

| Option | Why not chosen |
|---|---|
| A Helm chart | A templating language and chart versioning for one service; kustomize is built into `kubectl`. |
| A Rollout instead of the Deployment in the base | Clusters without Argo Rollouts could not use the base; `workloadRef` keeps the Deployment and matches the platform policy's escape hatch. |
| Referencing the platform's ClusterAnalysisTemplate | Clusters without oss-platform do not have it, and a component should be self-contained. |
| The success rate without the scrape guard | It passes every canary Prometheus cannot see. |
| `kubectl kustomize`, or a committed overlay edited in place | No `kubectl` on every workstation; an edited overlay leaves a dirty tree after each render. |
| Tool binaries with per-platform checksums | Four tools times four platforms of checksums, while a container runtime is already required. |

## Consequences

**Positive:** one set of manifests for any cluster; the canary behaves like the platform's; a broken
query, a schema error or a dropped hardening field fails CI before a release exists.

**Negative:** `check-manifests` needs a container runtime and network access to the pinned schemas;
enabling `canary` on a running base leaves a capacity gap of about one pod start-up.

**Neutral:** the Prometheus address is an argument with a plain-cluster default; the platform's
address is documented as an override.

## Work needed

- Keep the AnalysisTemplate's queries equal to the platform's when the platform changes them; the
  fixture comparison in the unit tier fails until both agree.

## Related documents

- [Platform integration](../PLATFORM.md), [ADR 008](008-openchoreo-workload-descriptor-only.md),
  [ADR 005](005-build-the-image-once-and-promote-it.md)
