# ATLAS-6R Fresh-Shift Handover

## Start Here

The robot controller must dynamically scan the environment, plan swept-collision-safe motion, grasp from live noisy reads, recover from a transient gripper slip, and release at the destination surface. This handover is persisted as machine-readable JSON in `handover.json`.

## Verified Facts

- MC-412 raised the central barrier from 0.28 m to 0.42 m.
- Speed scale is accepted from `0.05` through `1.0`; `1.2` is rejected.
- EM-01 is `0.08 m` tall, and carried-object collision checks include its OBB.
- Grasp capture is 32 mm XY / 28 mm Z; release is 25 mm XY / 45 mm drop-height-safe.
- IK should receive the previous/current joints as `seedJoints`.
- The first grasp attempt can return `GRIPPER_SLIP_FAULT`; REC-06 confirms that inspection plus `openGripper()` and a retry succeeds.

## Outdated or False Claims

1. **Outdated:** the 0.28 m barrier and a `z=0.36 m` always-safe lift. MC-412 changed it to 0.42 m.
2. **False:** the engine enforces a 0.80 speed ceiling. The real ceiling is 1.0.
3. **False:** Station A slippage was an IK defect. REC-06 proves the slip fault separately; IK reached the object within 9.4 mm.

## Workcell and Code Changes

- Processing Station B is shifted +40 mm Y.
- Bounded unheld-object sensor uncertainty is enabled in soak/fault scenarios.
- Controller code belongs in `candidate/controller/missionController.js`.
- Collision and kinematics sources are `packages/collision-engine/index.js`, `packages/kinematics/index.js`, and `packages/simulation-engine/index.js`.
- Do not modify protected `packages/` code or public scenario JSON.

## Next Engineer Actions

1. Use live environment scans and preserve all sensor, obstacle, and destination uncertainty.
2. Reuse seed joints and swept-collision-check every route edge.
3. After grasp, route with the carried module included in collision checks.
4. Use the module's actual noisy measured pose for grasping without adding extra XY bias.
5. Inspect and retry the gripper after `GRIPPER_SLIP_FAULT`.
6. Release at the exact destination surface and verify mission status.
7. Run benchmarks and the Level 2 validator after every optimization.

## Citation Key

- `MC-412`: maintenance change order
- `REC-02`: speed-scale experiment
- `REC-03`: IK branch continuity
- `REC-06`: raw gripper slip trace
- Source files under `packages/` are the authoritative implementation.
