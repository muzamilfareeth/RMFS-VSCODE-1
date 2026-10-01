I’ll compare the live engine and supporting simulation services with the V2 architecture document, then produce only a focused migration plan with no edits.

Read , lines 1 to 420

Read , lines 1 to 520

Read 

Read 

Read 

```text
RMFS V1 TO V2 MIGRATION PLAN

CURRENT CONCLUSION

The current architecture has the required V2 building blocks:

- EventScheduler
- ScheduledTask
- TaskTransitionService
- PhaseDurationService
- Task
- PathFinder
- EventStore
- SimulationStatistics

The main problem is orchestration inside SimulationEngine.

The system is scheduler-enabled, but it is not yet scheduler-driven.

The current flow is still:

run()
    -> create one task
    -> execute_task(task)
    -> execute_task() drains the scheduler
    -> task completes
    -> run() selects the next task

The V2 flow must become:

run()
    -> discover all pending shelves
    -> assign initial work to all available robots
    -> schedule all initial tasks
    -> run one global scheduler loop
    -> process task phases by event time
    -> assign new work when robots become available
    -> finish when no workload and no scheduled events remain

1. METHODS THAT MUST CHANGE

1.1 run()

run() requires the largest change.

Current responsibility:

- Build pending shelf list.
- Select a robot.
- Create a task.
- Call execute_task().
- Wait for completion.
- Select the next robot.

This creates sequential execution.

V2 responsibility:

- Build the pending required-shelf workload.
- Assign initial tasks to all available robots.
- Reserve each assigned robot.
- Reserve each assigned shelf.
- Schedule all initial tasks at the current simulation time.
- Own the global EventScheduler loop.
- Advance simulation time to the next event.
- Process all ready scheduled tasks.
- Assign new shelves when a robot's task completes.
- Stop only when:
  - no pending shelves remain, and
  - no scheduled events remain.

run() must become the owner of the simulation loop.

This is the most important migration change.

1.2 execute_task()

execute_task() currently contains a scheduler-draining loop.

That must change.

Current behavior:

- Schedules one task.
- Advances time.
- Pops scheduled events.
- Processes all phases.
- Returns only when the task is complete.

This blocks other tasks from starting.

V2 responsibility:

- Validate the task.
- Schedule the task's initial phase, or
- Process one ready task event depending on the chosen interface.

Recommended design:

execute_task() should become a non-blocking task-entry method.

It should:

- Validate the task.
- Register or schedule the task.
- Return immediately.

It must not run a private loop.

The global loop belongs only in run().

1.3 _execute_scheduled_phase()

This method is already close to the V2 model because it processes one scheduled task phase.

It must be reviewed and adjusted so that it:

- Processes one task event.
- Updates one logical phase.
- Schedules only that task's next event.
- Never advances the global simulation clock directly.
- Never drains the scheduler.
- Releases the robot when the task reaches a terminal state.
- Makes the completed robot available for another assignment.
- Notifies the global run loop that new work may be assigned.

It should remain the event-level execution handler.

The method should not become responsible for the entire simulation.

1.4 _schedule_task()

This method can remain structurally unchanged, but its usage must change.

It should continue to:

- Create a ScheduledTask.
- Use the current simulation time plus a delay.
- Add it to EventScheduler.

However, it must be called from:

- Initial task assignment.
- One-phase task processing.
- Follow-up task scheduling.

It must not be called from a private per-task simulation loop.

1.5 _select_nearest_required_shelf()

The method can mostly remain unchanged.

However, its caller must ensure that:

- The shelf is not already assigned.
- The shelf is not already completed.
- The robot is not already active.
- The pending list contains only available work.

The method itself calculates the nearest shelf for one robot. It does not need to own global workload coordination.

1.6 select_robot()

The current public method can remain for compatibility, but V2 scheduling should not rely on it alone.

Why?

It checks RobotStatus.IDLE, but a robot may be logically reserved for a task before its status changes.

V2 should either:

- Update the method to exclude active robot IDs, or
- Add a separate assignment-aware selection layer around it.

The minimum migration is to preserve the method and make active-assignment filtering part of the caller or selection logic.

1.7 _move_robot_along_path()

This method is already closer to V2 than the original V1 version because it no longer advances simulation time during movement.

That is correct for event-driven execution.

It should remain an atomic path application method for V2:

- Update the robot's final/current path position.
- Record the path distance once.
- Do not advance the global clock internally.

The scheduler should represent the movement duration.

However, this method does not model cell-level collisions. That is a known V2 limitation and should not be solved during the minimum migration.

1.8 _advance_time()

The method can remain, but its use must change.

In V2, the scheduler loop should set:

simulation_time = next_event_time

rather than accumulating each task's phase time independently inside task execution.

`_advance_time()` may still be useful for explicit duration changes, but it should not be used in a way that causes one task to advance the global clock while other tasks are waiting.

Recommended V2 rule:

- EventScheduler determines the next global time.
- run() updates the global simulation clock.
- Phase handlers calculate delays and schedule future events.
- Phase handlers do not independently run the clock.

2. METHODS THAT CAN REMAIN UNCHANGED

The following methods can remain mostly unchanged.

2.1 create_task()

`create_task()` can remain unchanged as a task-construction method.

It already:

- Creates one Task.
- Captures entity IDs.
- Captures the original shelf position.
- Stores service duration.
- Initializes TaskPhase.CREATED.

It should not run the task or schedule future execution.

One separate V2 concern is that Task IDs must remain unique when many tasks are created. The existing format is acceptable if each OrderLine has a unique line ID.

2.2 _get_robot_by_id()

This lookup helper can remain unchanged.

2.3 _get_shelf_by_id()

This lookup helper can remain unchanged.

The fallback shelf ID convention should remain consistent.

2.4 _get_station_by_id()

This lookup helper can remain unchanged.

2.5 select_station()

This method can remain unchanged for V2's basic nearest-station policy.

It already:

- Filters for picking stations.
- Uses PathFinder.
- Ignores unreachable stations.
- Applies deterministic station-ID tie-breaking.

Future station reservations are a separate concern.

2.6 _record_event()

This method can remain unchanged.

It records an event at the current global simulation time.

In V2, the event time becomes more meaningful because the global clock is driven by the scheduler.

2.7 _fail_task()

This method can remain mostly unchanged.

It should:

- Mark the task as FAILED.
- Set failure time.
- Store the failure reason.
- Record task_failed.
- Avoid scheduling a successor phase.
- Release any reserved robot or shelf if the migration tracks reservations.

The release responsibility must be added somewhere in the V2 orchestration flow.

3. ATTRIBUTES THAT MUST BE ADDED

V2 needs engine-level coordination state.

3.1 Active tasks

Recommended:

active_tasks: dict[str, Task]

Purpose:

- Track all tasks currently in execution.
- Support multiple simultaneous tasks.
- Identify which tasks are active at the current event time.
- Allow reporting and cleanup.

3.2 Active robot assignments

Recommended:

active_robot_tasks: dict[str, str]

Mapping:

robot_id -> task_id

Purpose:

- Prevent one robot from receiving multiple tasks.
- Treat a robot as unavailable immediately after assignment.
- Support releasing the robot when the task completes or fails.

This is necessary because RobotStatus may still be IDLE before the first scheduled phase runs.

3.3 Active shelf assignments

Recommended:

active_shelf_tasks: dict[str, str]

Mapping:

shelf_id -> task_id

Purpose:

- Prevent one shelf from being assigned to multiple tasks.
- Remove the shelf from pending work immediately upon assignment.
- Track transported shelves during execution.

3.4 Pending workload

The current run() uses a local pending list.

For V2, pending workload must remain available throughout the event loop.

Recommended conceptual state:

pending_required_shelves:
    collection of unassigned shelf requests

This may remain local to run() if helper methods receive it, but it must not disappear after the initial scheduling pass.

3.5 Completed tasks

Recommended:

completed_tasks: list[Task]

Purpose:

- Return completed tasks from run().
- Preserve task results.
- Separate completed tasks from active tasks.

This may remain a local run variable if no other method needs it.

3.6 Failed tasks

Recommended:

failed_tasks: list[Task]

Purpose:

- Preserve failed task results.
- Support debugging and reporting.
- Distinguish failed workload from unfinished workload.

This may also remain local to run(), but it should be intentionally tracked.

3.7 Optional active task registry

A single structure may combine task state and assignment state, but do not remove the conceptual distinction.

Minimum practical V2 state:

- active_tasks
- active_robot_tasks
- active_shelf_tasks

4. EVENT SCHEDULER REVIEW

EventScheduler does not require architectural modification for V2.

Its current operations are sufficient:

- schedule()
- pending_count()
- next_event_time()
- pop_ready_tasks()
- advance_time()

It can already store events for multiple tasks.

It can return all events ready at the same simulation time.

It can support a global event loop.

The list implementation is slower than a heap, but it is acceptable for V2 research-scale experiments.

Do not replace it with heapq yet.

4.1 EventScheduler responsibilities

It should remain responsible for:

- Storing ScheduledTask objects.
- Finding the next event time.
- Returning all ready tasks.
- Removing ready tasks.

It should not know about:

- Robots.
- Shelves.
- Stations.
- Orders.
- Task phases.
- Pathfinding.
- Statistics.

4.2 EventScheduler risks

The scheduler rejects duplicate Task IDs while an earlier ScheduledTask is still present.

This is compatible with the current pattern because ready events are removed before the next phase is scheduled.

The engine must ensure that:

- A task is not scheduled twice at the same time accidentally.
- A failed task does not schedule a successor.
- A completed task does not schedule a successor.
- A task cannot be scheduled after it has become terminal.

5. TASKTRANSITIONSERVICE REVIEW

TaskTransitionService does not require modification for basic V2.

Its mapping is already appropriate:

CREATED
    -> ROBOT_ASSIGNED
    -> MOVING_TO_SHELF
    -> SHELF_PICKED
    -> MOVING_TO_STATION
    -> AT_PICKING_STATION
    -> SERVICING
    -> RETURNING_SHELF
    -> SHELF_RETURNED
    -> COMPLETED

FAILED and COMPLETED are terminal.

The service correctly remains pure:

- It does not mutate tasks.
- It does not know simulation time.
- It does not schedule events.
- It does not move robots.

The V2 change belongs in SimulationEngine, not in TaskTransitionService.

5.1 Transition-related caution

The current `_execute_scheduled_phase()` sometimes performs multiple logical transitions inside one handler.

For example, during station arrival it transitions:

MOVING_TO_STATION
    -> AT_PICKING_STATION
    -> SERVICING

This may be acceptable if both transitions happen at the same simulation timestamp.

However, for clearer event semantics, V2 should decide whether:

- Station arrival and service start are one event boundary, or
- They are two events at the same simulation time.

This is a simulation-engine design choice, not a TaskTransitionService change.

6. PHASEDURATION SERVICE REVIEW

PhaseDurationService does not require modification for basic V2.

It already provides durations for:

- MOVING_TO_SHELF
- MOVING_TO_STATION
- RETURNING_SHELF
- SHELF_PICKED
- SERVICING

It also validates non-negative inputs.

The engine should use it to calculate the delay before scheduling a task's next event.

The service should not advance global time itself.

6.1 Important usage correction

The current engine correctly uses PhaseDurationService to calculate delays, but the phase handler must not treat those durations as permission to advance the global clock immediately.

Correct V2 behavior:

1. Calculate duration.
2. Schedule the next event at:
   current simulation time + duration.
3. Return control to run().
4. Let the global scheduler move time to the next event.

Incorrect behavior:

1. Calculate duration.
2. Immediately add duration to global time.
3. Continue executing the same task.

7. CURRENT PHASE HANDLER RISKS

The current `_execute_scheduled_phase()` has several migration risks.

7.1 Movement happens before movement time elapses

When a movement phase starts, `_move_robot_along_path()` updates the robot position immediately.

The engine then schedules the next event in the future.

This means the robot appears at its destination during the elapsed movement interval.

This is acceptable for an atomic V2 movement abstraction, but it must be documented.

For accurate multi-robot behavior, movement should later be represented by:

- A reservation for the path.
- Per-cell movement events.
- Or a path occupancy model.

7.2 Shelf transport state is updated at phase boundaries

The shelf position is updated when the station is reached and when the original location is reached.

This is acceptable for an atomic transport model.

It means the shelf does not have intermediate positions during transport.

7.3 No robot reservation during scheduling

This is the largest correctness risk for initial V2 scheduling.

If all initial tasks are created before execution begins, every robot may still have status IDLE.

The assignment code could select the same robot multiple times.

An active assignment registry is required.

7.4 No shelf reservation during scheduling

A required shelf must be removed from pending workload when assigned, not after completion.

Otherwise multiple robots may receive the same shelf.

8. METHODS TO CHANGE: PRIORITY ORDER

Migration should be done in this order.

Step 1:
Change run() to build the pending workload once.

Step 2:
Add active robot and shelf assignment tracking.

Step 3:
Create and schedule initial tasks for all available robots.

Step 4:
Move the global scheduler loop into run().

Step 5:
Make execute_task() non-blocking.

Step 6:
Keep _execute_scheduled_phase() as the single-phase event handler.

Step 7:
Release a robot when its task completes or fails.

Step 8:
Assign the next pending shelf to released robots.

Step 9:
Run V2 timing tests.

9. METHODS TO LEAVE ALONE FIRST

Do not change initially:

- create_task()
- select_station()
- _get_robot_by_id()
- _get_shelf_by_id()
- _get_station_by_id()
- _record_event()
- EventScheduler
- TaskTransitionService
- PhaseDurationService
- PathFinder

The main V2 change belongs in orchestration.

10. V1 TO V2 MIGRATION RISKS

10.1 Same robot assigned multiple tasks

Cause:

- Robot status remains IDLE before its first scheduled phase is processed.

Mitigation:

- Track active robot assignments immediately upon scheduling.
- Exclude assigned robots from subsequent selection.

10.2 Same shelf assigned multiple tasks

Cause:

- Shelf remains in pending workload until task completion.

Mitigation:

- Remove the shelf request from pending work at assignment time.
- Track active shelf assignments.

10.3 Duplicate scheduler entries

Cause:

- A task is scheduled more than once before its previous event is popped.

Mitigation:

- Schedule each task only after its current event is removed.
- Keep one pending scheduled event per task.

10.4 Incorrect time advancement

Cause:

- A phase handler directly advances global time instead of scheduling a future event.

Mitigation:

- Only run() advances the global simulation clock to the next event time.
- Phase handlers calculate delays and schedule successor events.

10.5 Incorrect completion conditions

Cause:

- A task or order is marked complete before shelf return.

Mitigation:

- Completion must occur only after:
  - return movement finishes,
  - shelf is restored,
  - shelf is no longer carried.

10.6 Robot state visible too early

Cause:

- Atomic path movement updates the robot position before movement duration has elapsed.

Mitigation:

- Accept this as a documented V2 simplification.
- Add path reservations or per-cell movement events later.

10.7 Station conflicts

Cause:

- Multiple robots may select or reach the same picking station.

Mitigation for basic V2:

- Allow this only if the station model is currently treated as infinitely available.
- Otherwise add station reservation state before claiming true physical parallelism.

10.8 Collision risk

Cause:

- PathFinder currently considers shelf positions but not other robots or moving pods.

Mitigation:

- Declare V2 as independent event-parallel execution.
- Defer collision-aware routing to a later version.
- Do not claim full physical multi-robot collision realism yet.

10.9 Event ordering at equal timestamps

Cause:

- Multiple tasks may become ready at the same simulation time.

Mitigation:

- Process ready tasks deterministically.
- Preserve scheduler insertion order for now.
- Add explicit event sequence ordering later if needed.

10.10 Failure recovery

Cause:

- A failed task may leave robot or shelf assignment state reserved.

Mitigation:

- Release active robot and shelf reservations in the failure path.
- Do not schedule a successor phase.

10.11 Reusing engine instances

Cause:

- Event scheduler, statistics, task registries, and simulation time may contain state from a previous run.

Mitigation:

- Define whether one SimulationEngine supports one run or multiple runs.
- For V2, a fresh engine per experiment is the safest approach.
- If reuse is required, add an explicit reset boundary.

11. MINIMUM ARCHITECTURE CHANGE

The minimum change is not to rewrite every service.

The minimum change is:

Make run() the single owner of the global event loop.

Then:

- Schedule all initial tasks before processing events.
- Process one task phase per ready event.
- Schedule successor phases rather than executing them immediately.
- Track active robots and shelves.
- Assign new work only when a robot reaches a terminal task state.
- Continue until pending work and scheduled work are both empty.

12. FINAL MIGRATION PLAN

PHASE 1: PREPARE STATE

Add engine-level state for:

- Active tasks.
- Active robot assignments.
- Active shelf assignments.
- Pending workload.
- Completed tasks.
- Failed tasks.

PHASE 2: SEPARATE SCHEDULING FROM EXECUTION

Change execute_task() so it no longer drains EventScheduler.

It should schedule or register a task and return.

The global event loop belongs to run().

PHASE 3: INITIAL PARALLEL ASSIGNMENT

In run():

- Discover all required shelf requests.
- Iterate through available robots.
- Select a distinct nearest shelf for each robot.
- Select a station.
- Create a Task.
- Mark the robot and shelf as active.
- Schedule the task at the current simulation time.

PHASE 4: GLOBAL EVENT LOOP

In run():

- Read the next event time.
- Set simulation_time to that value.
- Pop all ready tasks.
- Process each task phase once.
- Schedule successor phases.
- Release resources for completed or failed tasks.
- Assign new work to newly idle robots.

PHASE 5: VALIDATE TERMINATION

Stop only when:

- pending workload is empty, and
- EventScheduler has no scheduled tasks, and
- active task state is empty.

PHASE 6: VALIDATE METRICS

Compare:

- Total distance.
- Per-robot distance.
- Completed task count.
- Service time.
- Final simulation time.

For parallel execution, final simulation time should generally approach the largest robot workload, not the sum of all workloads, subject to service and resource constraints.

FINAL RECOMMENDATION

EventScheduler:
    Keep unchanged for V2.

TaskTransitionService:
    Keep unchanged for V2.

PhaseDurationService:
    Keep unchanged for V2.

PathFinder:
    Keep unchanged for the minimum V2 migration.

SimulationEngine methods that must change:

- run()
- execute_task()
- _execute_scheduled_phase()

SimulationEngine methods that may need small supporting changes:

- _schedule_task()
- _select_nearest_required_shelf()
- select_robot()
- _fail_task()

SimulationEngine methods that can remain unchanged:

- create_task()
- select_station()
- _get_robot_by_id()
- _get_shelf_by_id()
- _get_station_by_id()
- _record_event()
- _move_robot_along_path()
- _advance_time(), provided the global event loop controls time

Required new engine state:

- active task registry.
- active robot assignment registry.
- active shelf assignment registry.
- persistent pending workload during the event loop.
- completed and failed task collections.

The central migration rule is:

V1 executes one complete task at a time.

V2 schedules many tasks first and lets one global event loop advance the entire warehouse.
```