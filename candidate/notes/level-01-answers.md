# Level 1 Engineering Answers

1. I implemented the controller in JavaScript. It reads live object, destination, platform, and obstacle data, then uses a 3D collision-checked A* search over top-down IK poses to generate dynamically routed joint-space paths.

2. Swept collision checking of arm links, gripper, platforms, obstacles, and the carried box mattered most. The controller uses high hover positions, exact grasp/release poses, and valid IK branches selected from the current robot state.

3. The unheld object pose is used directly for the grasp, without applying an extra bias. On `GRIPPER_SLIP_FAULT`, the controller inspects the gripper, opens it if empty, and retries once. The bounded noise remains within the documented grasp envelope.

4. The custom `custom_outer_route` scenario adds a rotated module, bounded sensor noise, and a central high guard that requires a dynamic route. It could still be broken by a layout that closes both outer corridors or places an obstacle above every reachable hover level. I verified the final placement, collision, constraint, and repeatability criteria with real simulator runs rather than only reading the source.
