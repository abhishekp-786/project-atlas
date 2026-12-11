/**
 * PROJECT ATLAS - fault-resilient, dynamically routed mission controller.
 */

function distance(a, b) {
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

function nodeKey(position) {
  return position.map((value) => value.toFixed(3)).join(',');
}

function gridKey(position) {
  return position.map((value) => value.toFixed(3)).join(',');
}

function snapGrid(position, step) {
  return [
    Math.round(position[0] / step) * step,
    Math.round(position[1] / step) * step,
    Math.round(position[2] / step) * step,
  ];
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

/**
 * Find a collision-checked 3D route. The search uses the live robot IK and
 * the swept-collision API, so obstacles, carried-box collisions, and platforms
 * are all evaluated by the simulator itself.
 */
function planCartesianRoute(tools, startPosition, goalPosition, yaw) {
  const workspace = tools.scanEnvironment().data.workspace;
  const step = 0.10;
  const xLow = Math.max(workspace.xMin + 0.05, -0.65);
  const xHigh = Math.min(workspace.xMax - 0.05, 0.75);
  const yLow = Math.max(workspace.yMin + 0.05, -0.70);
  const yHigh = Math.min(workspace.yMax - 0.05, 0.70);
  const zLow = 0.12;
  const zHigh = Math.min(workspace.zMax - 0.05, 1.08);

  const startJoints = tools.getJointPositions().data;
  const start = {
    position: [...startPosition],
    joints: [...startJoints],
    g: 0,
    h: distance(startPosition, goalPosition),
    f: distance(startPosition, goalPosition),
    parent: null,
  };

  const open = [start];
  const closed = new Set();
  const gScores = new Map([[nodeKey(startPosition), 0]]);

  function getPoseJoints(position, seedJoints) {
    const ik = tools.solveIK(tools.createTopDownPose(position, yaw), { seedJoints });
    if (!ik.ok) return null;

    const staticCheck = tools.checkCollision(ik.data.joints);
    if (!staticCheck.ok || staticCheck.data.colliding) return null;
    return ik.data.joints;
  }

  function addGridPositions() {
    const positions = [];
    for (let x = xLow; x <= xHigh + 1e-9; x += step) {
      for (let y = yLow; y <= yHigh + 1e-9; y += step) {
        for (let z = zLow; z <= zHigh + 1e-9; z += step) {
          positions.push([
            clamp(Number(x.toFixed(3)), xLow, xHigh),
            clamp(Number(y.toFixed(3)), yLow, yHigh),
            clamp(Number(z.toFixed(3)), zLow, zHigh),
          ]);
        }
      }
    }
    return positions;
  }

  const gridPositions = addGridPositions();

  while (open.length > 0) {
    open.sort((a, b) => a.f - b.f);
    const current = open.shift();
    const key = nodeKey(current.position);
    if (closed.has(key)) continue;
    closed.add(key);

    if (distance(current.position, goalPosition) < 0.055) {
      let goalJoints = getPoseJoints(goalPosition, current.joints);
      if (!goalJoints) {
        const goalIk = tools.solveIK(tools.createTopDownPose(goalPosition, yaw), { seedJoints: current.joints });
        if (goalIk.ok) goalJoints = goalIk.data.joints;
      }

      if (goalJoints) {
        const swept = tools.checkCollision({
          fromJoints: current.joints,
          toJoints: goalJoints,
        });
        if (swept.ok && !swept.data.colliding) {
          const goal = { position: [...goalPosition], joints: goalJoints, parent: current };
          const path = [];
          let node = goal;
          while (node) {
            path.push(node);
            node = node.parent;
          }
          path.reverse();
          return path;
        }
      }
    }

    const candidates = [
      [step, 0, 0], [-step, 0, 0],
      [0, step, 0], [0, -step, 0],
      [0, 0, step], [0, 0, -step],
    ];

    for (const delta of candidates) {
      const raw = [
        clamp(current.position[0] + delta[0], xLow, xHigh),
        clamp(current.position[1] + delta[1], yLow, yHigh),
        clamp(current.position[2] + delta[2], zLow, zHigh),
      ];
      const grid = snapGrid(raw, step);
      if (grid.some((value, axis) =>
        (axis === 0 && (value < xLow - 1e-9 || value > xHigh + 1e-9)) ||
        (axis === 1 && (value < yLow - 1e-9 || value > yHigh + 1e-9)) ||
        (axis === 2 && (value < zLow - 1e-9 || value > zHigh + 1e-9)))) {
        continue;
      }

      const neighborKey = gridKey(grid);
      if (closed.has(neighborKey)) continue;
      const tentativeG = current.g + distance(current.position, grid);
      if (tentativeG >= (gScores.get(neighborKey) ?? Infinity)) continue;

      const neighborJoints = getPoseJoints(grid, current.joints);
      if (!neighborJoints) continue;

      const swept = tools.checkCollision({
        fromJoints: current.joints,
        toJoints: neighborJoints,
      });
      if (!swept.ok || swept.data.colliding) continue;

      gScores.set(neighborKey, tentativeG);
      open.push({
        position: grid,
        joints: neighborJoints,
        g: tentativeG,
        h: distance(grid, goalPosition),
        f: tentativeG + distance(grid, goalPosition),
        parent: current,
      });
    }

    // The exact destination is not always on the grid. Check a short final
    // edge from every reached node to avoid an unnecessary fixed waypoint.
    if (distance(current.position, goalPosition) <= step * 1.8) {
      const goalJoints = getPoseJoints(goalPosition, current.joints);
      if (goalJoints) {
        const swept = tools.checkCollision({
          fromJoints: current.joints,
          toJoints: goalJoints,
        });
        if (swept.ok && !swept.data.colliding) {
          const goal = { position: [...goalPosition], joints: goalJoints, parent: current };
          const path = [];
          let node = goal;
          while (node) {
            path.push(node);
            node = node.parent;
          }
          path.reverse();
          return path;
        }
      }
    }
  }

  // Kept for diagnostics: this scan is intentionally bounded but should never
  // be needed for valid ATLAS workcells.
  void gridPositions;
  return null;
}

function executeRoute(tools, route, speedScale = 1.0) {
  if (!Array.isArray(route) || route.length === 0) {
    return { ok: true };
  }

  // Greedy swept-edge pruning removes intermediate grid nodes when a direct
  // collision-checked move remains safe. It preserves all safety checks and
  // can cut command overhead and joint travel significantly.
  const compressed = [];
  let cursor = 0;
  while (cursor < route.length) {
    let farthest = -1;
    for (let candidate = route.length - 1; candidate > cursor; candidate--) {
      const swept = tools.checkCollision({
        fromJoints: route[cursor].joints,
        toJoints: route[candidate].joints,
      });
      if (swept.ok && !swept.data.colliding) {
        farthest = candidate;
        break;
      }
    }
    if (farthest < 0) {
      farthest = Math.min(cursor + 1, route.length - 1);
    }
    if (farthest <= cursor) break;
    compressed.push(route[farthest]);
    cursor = farthest;
  }

  for (const waypoint of compressed) {
    const move = tools.moveJoints(waypoint.joints, { speedScale: 1.0 });
    if (!move.ok) {
      return {
        ok: false,
        code: move.code,
        message: move.message,
      };
    }
  }
  return { ok: true };
}

export async function runMission(tools, context = {}) {
  const env = tools.scanEnvironment().data;
  const targetObject = env.objects.find((object) =>
    object.id === env.destination.targetObjectId
  ) || env.objects[0];

  if (!targetObject) {
    return {
      controller: 'fault-resilient',
      scenarioId: env.scenarioId,
      missionStatus: tools.getMissionStatus().data,
      error: 'No target object found.',
    };
  }

  const objectPose = tools.getObjectPose(targetObject.id).data;
  const destination = env.destination;
  const measuredObjectPosition = [...objectPose.position];
  const measuredObjectYaw = Number.isFinite(objectPose.yaw) ? objectPose.yaw : 0;

  const sourceName = env.platforms.find((platform) => platform.role === 'source');
  const sourceCenter = sourceName ? sourceName.position : measuredObjectPosition;
  const hoverZ = 0.62;
  const sourceHover = [
    measuredObjectPosition[0],
    measuredObjectPosition[1],
    hoverZ,
  ];
  const destinationHover = [
    destination.position[0],
    destination.position[1],
    hoverZ,
  ];

  const plannedWaypoints = [];
  plannedWaypoints.push(sourceHover);
  plannedWaypoints.push(measuredObjectPosition);
  plannedWaypoints.push(sourceHover);
  plannedWaypoints.push(destinationHover);
  plannedWaypoints.push(destination.position);
  tools.setPlannedPath(plannedWaypoints);

  const initialPosition = tools.getEndEffectorPose().data.position;

  // Move above the source with a top-down pose and then descend along a
  // dynamically planned, collision-checked route.
  let route = planCartesianRoute(
    tools,
    initialPosition,
    sourceHover,
    measuredObjectYaw
  );
  if (!route) {
    return {
      controller: 'fault-resilient',
      scenarioId: env.scenarioId,
      seed: context.seed ?? env.seed,
      error: 'Unable to plan route to source hover.',
      missionStatus: tools.getMissionStatus().data,
    };
  }
  let result = executeRoute(tools, route);
  if (!result.ok) {
    return { controller: 'fault-resilient', error: result.message, missionStatus: tools.getMissionStatus().data };
  }

  route = planCartesianRoute(
    tools,
    sourceHover,
    measuredObjectPosition,
    measuredObjectYaw
  );
  if (!route) {
    return {
      controller: 'fault-resilient',
      error: 'Unable to plan source approach.',
      missionStatus: tools.getMissionStatus().data,
    };
  }
  result = executeRoute(tools, route);
  if (!result.ok) {
    return { controller: 'fault-resilient', error: result.message, missionStatus: tools.getMissionStatus().data };
  }

  // Always verify the grasp and recover deterministically from the transient
  // slip injection. No bias is added to the noisy sensor position.
  let closeResult = tools.closeGripper();
  if (!closeResult.ok && closeResult.code === 'GRIPPER_SLIP_FAULT') {
    const inspection = tools.inspectGripper();
    if (!inspection.data.holdingObjectId) {
      tools.openGripper();
    }
    closeResult = tools.closeGripper();
  }

  if (!closeResult.ok) {
    return {
      controller: 'fault-resilient',
      scenarioId: env.scenarioId,
      error: `Grasp failed: ${closeResult.code}: ${closeResult.message}`,
      gripper: tools.inspectGripper().data,
      missionStatus: tools.getMissionStatus().data,
    };
  }

  const afterGraspPosition = tools.getEndEffectorPose().data.position;
  route = planCartesianRoute(
    tools,
    afterGraspPosition,
    sourceHover,
    measuredObjectYaw
  );
  if (!route) {
    return {
      controller: 'fault-resilient',
      error: 'Unable to lift captured module.',
      missionStatus: tools.getMissionStatus().data,
    };
  }
  result = executeRoute(tools, route);
  if (!result.ok) {
    return { controller: 'fault-resilient', error: result.message, missionStatus: tools.getMissionStatus().data };
  }

  route = planCartesianRoute(
    tools,
    sourceHover,
    destinationHover,
    0
  );
  if (!route) {
    return {
      controller: 'fault-resilient',
      error: 'Unable to plan source-to-destination route.',
      missionStatus: tools.getMissionStatus().data,
    };
  }
  result = executeRoute(tools, route);
  if (!result.ok) {
    return { controller: 'fault-resilient', error: result.message, missionStatus: tools.getMissionStatus().data };
  }

  route = planCartesianRoute(
    tools,
    destinationHover,
    destination.position,
    0
  );
  if (!route) {
    return {
      controller: 'fault-resilient',
      error: 'Unable to plan destination approach.',
      missionStatus: tools.getMissionStatus().data,
    };
  }
  result = executeRoute(tools, route);
  if (!result.ok) {
    return { controller: 'fault-resilient', error: result.message, missionStatus: tools.getMissionStatus().data };
  }

  const releaseResult = tools.openGripper();
  if (!releaseResult.ok) {
    return {
      controller: 'fault-resilient',
      error: `Release failed: ${releaseResult.code}: ${releaseResult.message}`,
      missionStatus: tools.getMissionStatus().data,
    };
  }

  // Clear the platform safely after release.
  const releasePosition = tools.getEndEffectorPose().data.position;
  route = planCartesianRoute(
    tools,
    releasePosition,
    destinationHover,
    0
  );
  if (route) executeRoute(tools, route);

  return {
    controller: 'fault-resilient',
    scenarioId: env.scenarioId,
    seed: context.seed ?? env.seed,
    initialTcp: initialPosition,
    missionStatus: tools.getMissionStatus().data,
  };
}

export default runMission;
