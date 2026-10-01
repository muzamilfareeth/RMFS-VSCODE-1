RMFS V2 ARCHITECTURE REVIEW

SUMMARY

The current EventScheduler is capable of supporting true parallel discrete-event execution, but SimulationEngine is still using it sequentially.

The main problem is not that EventScheduler is missing.

The main problem is how SimulationEngine calls it.

Current behavior:

run()
    -> selects one robot
    -> creates one task
    -> calls execute_task()
    -> execute_task() runs until that task finishes
    -> only then run() selects the next robot

This means the scheduler is being used inside each task instead of driving all tasks together.

That explains the observation:

4 robots
6 required shelves
Simulation time = 157 seconds
Total distance = 61

The distance may be correct as the sum of robot travel, but the time behaves like the sum of task workloads instead of the maximum parallel workload.

1. IS EVENTSCHEDULER CAPABLE OF TRUE PARALLEL EXECUTION?

Yes, conceptually.

The current EventScheduler already provides the important discrete-event operations:

- schedule()
- pending_count()
- next_event_time()
- pop_ready_tasks()
- advance_time()

It can hold scheduled tasks from multiple robots.

Example:

At simulation time 0:

Task T1 for Robot R1 -> event time 0
Task T2 for Robot R2 -> event time 0
Task T3 for Robot R3 -> event time 0
Task T4 for Robot R4 -> event time 0

The scheduler can return all four tasks when the current time is 0.

Then each task can schedule its next phase at a future time:

T1 -> next event at 15
T2 -> next event at 12
T3 -> next event at 18
T4 -> next event at 10

The scheduler advances to the smallest event time, 10.

It does not need to execute tasks on separate Python threads to model parallel warehouse activity.

In a discrete-event simulation, "parallel" means:

- Multiple robots have independent future events.
- Events are ordered by simulation time.
- The global clock jumps from event time to event time.
- Tasks at the same timestamp are processed together or deterministically in sequence.

Therefore, the list-based EventScheduler is sufficient for a small V2 prototype.

It is not the most efficient implementation for a very large simulation because it searches the list for the minimum event every time. However, that is a performance limitation, not a conceptual limitation.

For V2:

- A list is acceptable.
- heapq can be introduced later.
- The architecture should not be redesigned yet.

2. WHICH SIMULATIONENGINE METHODS PREVENT PARALLEL EXECUTION?

The main blocking methods are:

- run()
- execute_task()

There are also design limitations in:

- _execute_scheduled_phase()
- _move_robot_along_path()

2.1 run() is the primary bottleneck

The current run() method does this:

1. Select a robot.
2. Select a shelf.
3. Select a station.
4. Create a task.
5. Call execute_task(task).
6. Wait until execute_task() returns.
7. Remove the shelf from pending work.
8. Continue to the next robot.

The critical line is conceptually:

execute_task(task)

Because execute_task() does not return until the complete task has finished, the next robot cannot start at the same simulation time.

Current flow:

R1 task starts
R1 task finishes
R2 task starts
R2 task finishes
R3 task starts
R3 task finishes

This is sequential execution.

Desired V2 flow:

R1 task is scheduled
R2 task is scheduled
R3 task is scheduled
R4 task is scheduled

Then the event scheduler drives all of them together.

2.2 execute_task() is also a primary bottleneck

The current execute_task() contains its own event loop:

- Schedule the task.
- While tasks are pending:
  - Find the next event time.
  - Advance simulation time.
  - Pop ready tasks.
  - Execute their phases.

Because execute_task() owns this loop, it drains the scheduler before returning.

That makes execute_task() a blocking method.

Even though the task uses ScheduledTask internally, it still behaves like:

execute one complete task synchronously

Instead of:

register one task with the global simulation scheduler

For V2, the global event loop must live outside an individual task execution method.

2.3 _execute_scheduled_phase() has a limited parallelism model

The phase handler itself is closer to the desired architecture because it processes one ready phase and schedules the next phase.

However, it currently assumes that the engine can safely process one task event at a time without checking:

- Robot conflicts.
- Station conflicts.
- Cell conflicts.
- Shelf conflicts.
- Two robots moving through the same cells.
- Two robots reaching the same station.

This is acceptable for a first V2 approximation if the project explicitly uses independent robot execution.

It is not yet sufficient for physically accurate multi-robot collision simulation.

2.4 _move_robot_along_path() is an atomic movement operation

The current movement helper updates the robot through the entire path immediately.

It does not create an event for every cell.

That means:

- The robot position changes immediately when the movement phase starts.
- The simulation clock advances later through a scheduled duration.
- Other robots cannot observe intermediate positions during the path.
- Collision detection cannot yet happen per cell.

This is not the reason the current simulation is sequential, but it limits the realism of V2 parallel execution.

For V2, this can be accepted as a simplified movement model:

- A robot reserves or follows a complete path.
- The path has a known duration.
- The event loop schedules the next phase after that duration.

For a later version, movement can be split into per-cell events.

3. DOES execute_task() BLOCK THE SCHEDULER?

Yes.

The current execute_task() blocks the scheduler from being used as a global simulation driver.

Its behavior is:

1. Schedule one task.
2. Enter a while loop.
3. Process scheduled phases.
4. Continue until the task has no remaining events.
5. Return only after the task is complete or failed.

This means that when run() calls execute_task() for Robot R1, no other robot task is submitted to the scheduler before R1 finishes.

The scheduler is therefore local in practice, even though it is stored on SimulationEngine.

Current architecture:

run()
    -> execute_task(R1)
        -> scheduler loop for R1
    -> execute_task(R2)
        -> scheduler loop for R2
    -> execute_task(R3)
        -> scheduler loop for R3

Desired architecture:

run()
    -> create and schedule R1 task
    -> create and schedule R2 task
    -> create and schedule R3 task
    -> create and schedule R4 task
    -> global scheduler loop
        -> process all ready task events
        -> advance to next event time
        -> process all ready task events
        -> continue until scheduler is empty

The scheduler must be owned by the simulation run, not by one task execution call.

4. SHOULD run() SCHEDULE ALL ROBOT TASKS FIRST?

Yes.

For V2, run() should first assign and schedule the initial task for every available robot.

Conceptual flow:

1. Build the pending required-shelf workload.
2. Find all idle robots.
3. Assign one distinct required shelf to each available robot.
4. Create one Task per assignment.
5. Schedule all initial Task events at simulation time 0.
6. Start the global scheduler loop.
7. Let task events advance independently.
8. When a robot becomes idle, assign it another pending shelf.
9. Schedule the new task from the current simulation time.
10. Continue until all shelves are completed.

Initial state:

Simulation time = 0

Scheduler:

T1 for R1 -> time 0
T2 for R2 -> time 0
T3 for R3 -> time 0
T4 for R4 -> time 0

The global scheduler then processes all ready tasks.

This allows all robots to begin at the same simulation time.

5. IMPORTANT ASSIGNMENT ISSUE

The current run() cannot simply schedule tasks without changing anything else.

It currently leaves robots in IDLE status until their task phase is processed.

If run() schedules multiple tasks before the scheduler starts, the same robot could potentially be selected more than once unless assignments are reserved.

V2 therefore needs a way to reserve assignments before execution begins.

Possible solutions:

Option A:
Maintain an engine-level set of assigned robot IDs.

Option B:
Maintain an engine-level mapping from robot ID to active task ID.

Option C:
Set robots to a busy status during task assignment.

Option D:
Create a separate assignment registry.

The smallest V2 approach is likely:

- Maintain active task assignments in SimulationEngine.
- Treat a robot with an active scheduled task as unavailable.
- Do not rely only on RobotStatus before the scheduled phase begins.

The same problem applies to shelves:

- A shelf must not be assigned to two tasks.
- Removing it from the pending set at assignment time is necessary.
- It should not wait until task completion to be removed from the workload.

In V1, pending work is removed after execute_task() returns.

In V2, it must be removed when the task is assigned and scheduled.

Otherwise, another robot can receive the same required shelf before the first task completes.

6. MINIMUM CHANGE FROM V1 TO V2

The minimum meaningful architectural change is:

Move ownership of the scheduler loop from execute_task() to run().

V1 behavior:

run()
    -> execute_task()
        -> schedule task
        -> run scheduler until task completes

V2 behavior:

run()
    -> create tasks for available robots
    -> schedule initial task events
    -> run one global scheduler loop
    -> schedule follow-up tasks when robots become idle

The key changes are:

1. execute_task() must stop draining the scheduler.
2. run() must schedule multiple initial tasks before advancing time.
3. run() must own the global event loop.
4. A task event must execute only one phase transition.
5. A completed task must make its robot available for a new assignment.
6. A completed or assigned shelf must be removed from pending workload immediately.
7. Active robot and shelf assignments must be tracked.
8. The scheduler must continue until no pending tasks and no scheduled events remain.

This is the minimum architecture required for true V2 parallel execution.

7. RECOMMENDED V2 RESPONSIBILITIES

run()

Should own:

- Workload discovery.
- Initial robot-task assignment.
- Pending shelf tracking.
- Active robot tracking.
- Global scheduler loop.
- Advancing simulation time.
- Assigning new work when robots become idle.
- Detecting simulation completion.

execute_task()

Should no longer be a complete blocking workflow.

It should become one of these:

Option A:
A phase-event handler that processes one ready scheduled task.

Option B:
A compatibility wrapper that schedules a task but does not run the global scheduler.

For the cleanest architecture, use Option A conceptually:

- execute_task() or a private phase handler processes one ready event.
- It changes one Task phase.
- It schedules the next Task event.
- It returns quickly.
- It never drains all future events.

_execute_scheduled_phase()

Should:

- Process one ready task phase.
- Use PathFinder for route calculation.
- Apply the phase transition.
- Advance or schedule the correct duration.
- Schedule the task's next event.
- Release the robot when the Task completes.
- Notify run() that new work may be assigned.

EventScheduler

Should:

- Store future ScheduledTask objects.
- Return the next event time.
- Return all tasks ready at that time.
- Remove ready tasks.
- Remain independent of robot and task execution rules.

TaskTransitionService

Should:

- Return the next lifecycle phase.
- Remain a pure phase mapping.

PhaseDurationService

Should:

- Calculate phase duration.
- Remain independent of scheduling.

8. CURRENT SCHEDULER LIMITATIONS

The existing EventScheduler is usable for V2, but it has limitations.

8.1 List-based minimum lookup

next_event_time() scans the entire list.

Complexity:

O(n)

For a small simulation, this is acceptable.

For many robots and events, heapq would be faster.

Do not change this yet if the V2 goal is architectural parallelism.

8.2 Duplicate task IDs

The scheduler rejects duplicate Task IDs.

This is correct, but a task may need to be removed before scheduling its next phase.

The current pop_ready_tasks() removes the ready ScheduledTask before the phase handler schedules the next one, so rescheduling the same Task ID is currently possible.

8.3 No event priority

If multiple tasks have the same next_event_time, the scheduler returns them in list insertion order.

This is deterministic if scheduling order is deterministic.

For V2, this is acceptable.

A future version may need an explicit tie-breaker such as:

- event time
- robot ID
- task ID
- event sequence number

8.4 No cancellation

There is no method to cancel a scheduled task.

A V2 failure path should ensure that failed tasks do not schedule future phases.

8.5 No resource reservation

The scheduler does not know about:

- Robots.
- Shelves.
- Stations.
- Paths.
- Collisions.

This is correct for clean separation, but SimulationEngine must manage resource ownership.

9. CURRENT PHASE EXECUTION PROBLEM

The current `_execute_scheduled_phase()` does not always represent a clean event boundary.

For example, in the MOVING_TO_STATION phase:

- It places the shelf at the station.
- Transitions to AT_PICKING_STATION.
- Records station arrival.
- Immediately transitions to SERVICING.
- Records service start.
- Schedules service completion.

This is acceptable if station arrival and service start happen at the same simulation time.

However, the code should consistently treat each scheduled callback as one logical event boundary.

For example:

- Movement completion event.
- Shelf pickup completion event.
- Station arrival event.
- Service completion event.
- Shelf return completion event.

This makes event timing easier to understand and supports future statistics.

10. TRUE PARALLELISM WITHOUT THREADS

The simulator does not need Python threads for V2.

Discrete-event parallelism means:

Robot R1 has a future event at time 10.
Robot R2 has a future event at time 12.
Robot R3 has a future event at time 8.

The engine processes:

time 0
    schedule all initial work

time 8
    process R3 event

time 10
    process R1 event

time 12
    process R2 event

If multiple events occur at time 10:

- Process all ready events at time 10.
- Use deterministic insertion order or an explicit tie-breaker.
- Then advance to the next event time.

The global clock represents simulated time, not real execution time.

11. WHY THE CURRENT RESULT LOOKS SEQUENTIAL

The current time of 157 seconds with four robots and six shelves strongly suggests:

- Each task is fully executed before the next task is assigned.
- The scheduler is drained inside execute_task().
- run() is not scheduling all initial tasks first.
- Robot workload is being added sequentially.

In a parallel simulation, the total completion time should be closer to:

maximum completion time among robot workloads

Not:

sum of all robot workloads

The total distance of 61 may still be correct because distance is an aggregate over all robots.

The key evidence is the simulation time, not the distance.

Expected relationship:

Sequential:
    total_time ≈ workload_R1 + workload_R2 + workload_R3 + workload_R4

Parallel:
    total_time ≈ max(workload_R1, workload_R2, workload_R3, workload_R4)

The exact value may differ because of:

- Unequal assignment.
- Shared stations.
- Waiting.
- Conflicts.
- Dynamic reassignment.
- Service timing.

12. MINIMUM V2 DESIGN

The smallest V2 architecture should be:

SimulationEngine
    owns:
        Warehouse
        PathFinder
        EventScheduler
        SimulationStatistics
        EventStore
        active task registry
        pending shelf workload

run()
    performs:
        collect pending required shelves
        assign initial tasks to available robots
        schedule all initial tasks at current simulation time
        process global event loop
        assign new work when robots finish
        stop when workload and scheduler are empty

execute_task()
    performs:
        process or schedule one task
        must not run a private full simulation loop

_execute_scheduled_phase()
    performs:
        process one phase event
        update one task
        schedule its next phase

EventScheduler
    performs:
        store future task events
        return earliest event time
        return ready events

Task
    stores:
        mission state
        robot ID
        shelf ID
        station ID
        phase

PathFinder
    performs:
        route calculations only

SimulationStatistics
    performs:
        metric updates only

EventStore
    performs:
        event storage only

13. WHAT SHOULD NOT BE CHANGED FOR V2

Do not redesign:

- TaskPhase.
- ScheduledTask.
- EventScheduler.
- PathFinder.
- EventStore.
- SimulationStatistics.
- Robot model.
- Warehouse model.

Do not add:

- PPO.
- Threads.
- Async execution.
- A new scheduler.
- A new pathfinder.
- Fixed warehouse regions.
- Hardcoded robot zones.

The existing architecture is close to supporting V2.

The main issue is orchestration ownership.

14. FINAL ANSWERS

QUESTION 1:
Is the current EventScheduler architecture capable of true parallel execution?

Answer:

Yes, for a small discrete-event V2 simulator.

It can schedule multiple tasks and advance one global clock through the earliest event times.

It does not need heapq yet.

It does not need threads.

However, SimulationEngine is not currently using it globally.

QUESTION 2:
Which methods prevent parallel execution?

Answer:

The main blockers are:

- run()
- execute_task()

run() calls execute_task() for each robot before assigning the next one.

execute_task() owns a private scheduler-draining loop.

Secondary limitations exist in:

- _execute_scheduled_phase()
- _move_robot_along_path()

These methods currently process a complete movement path atomically and do not model cell-level conflicts.

QUESTION 3:
Does execute_task() block the scheduler?

Answer:

Yes.

It schedules one task and then drains all events for that task before returning.

This prevents run() from scheduling other robot tasks at the same simulation start time.

QUESTION 4:
Should run() schedule all robot tasks first?

Answer:

Yes.

run() should:

1. Discover pending required shelves.
2. Assign distinct shelves to available robots.
3. Create all initial tasks.
4. Schedule all initial tasks at the current simulation time.
5. Start one global scheduler loop.
6. Assign more work whenever a robot becomes idle.
7. Continue until all workload and events are complete.

QUESTION 5:
What is the minimum change required for V2?

Answer:

The minimum required change is to move scheduler-loop ownership from execute_task() to run().

Specifically:

- Remove the full scheduler-draining loop from execute_task().
- Make task execution process one scheduled phase at a time.
- Let run() own the global event loop.
- Schedule initial tasks for all available robots before advancing time.
- Track active robot assignments so one robot cannot receive multiple tasks.
- Remove shelves from pending workload when assigned, not only after completion.
- Assign new shelves when tasks complete.

This is the smallest architecture change that converts the system from sequential task execution to event-driven parallel execution.

15. FINAL ARCHITECTURAL PRINCIPLE

The current system is scheduler-enabled but not scheduler-driven.

Current model:

Each task runs its own small simulation.

Required V2 model:

The entire warehouse runs one shared discrete-event simulation.

That distinction is the core change.