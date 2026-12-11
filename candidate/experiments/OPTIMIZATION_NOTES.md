# Level 2 Optimization Notes

## Baseline

Baseline captured before optimization on 2026-12-11 with two seeded runs per scenario, start seed 100.

| Metric | Baseline |
|---|---:|
| Aggregate simulated time | 18.6266 s |
| Aggregate joint movement | 18.8499 rad |
| Aggregate TCP path | 3.3401 m |
| Aggregate command count | 31.83 |
| Reliability | 12/12 runs, 0 collisions, 0 violations |

## Hypothesis

The route planner generated a 0.10 m grid of intermediate joint moves. It could reduce command-count and dispatch overhead substantially if the route was greedily pruned using the existing swept-collision engine, while preserving the carried object in the final collision scene.

The controller also used `speedScale = 0.80` even though the engine accepts `1.0`. Running valid motion at the verified maximum could reduce simulated motion time without disabling safety checks.

## Change

1. Added greedy route-edge pruning in `candidate/controller/missionController.js`.
2. For each route node, the controller finds the farthest later node with a collision-free direct swept check.
3. Every emitted edge is still swept-checked by `moveJoints()`.
4. Normal route moves now use `speedScale = 1.0`.
5. Grasp and release handling remains unchanged.

## After Optimization

Two seeded runs per scenario, start seed 100:

| Metric | Baseline | Optimized | Improvement |
|---|---:|---:|---:|
| Average simulated time | 18.6266 s | 7.0043 s | 62.40% |
| Average joint movement | 18.8499 rad | 15.6994 rad | 16.71% |
| Average TCP path | 3.3401 m | 3.3537 m | -0.41% |
| Average command count | 31.83 | 9.17 | 71.19% |

Reliability remained 12/12 successes, with zero collisions and zero constraint violations.

## Safety Trade-off

The optimization does not reduce geometric clearance or remove collision checks. Direct edges are limited to positions proven collision-free by the swept-collision API, including the carried module. The trade-off is a faster, more direct joint-space segment between retained nodes, with less intermediate dashboard granularity and less conservative simulated cycle time. The maximum valid `speedScale` is used only after the existing joint-limit and collision validation.
