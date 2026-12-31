# Conditions of GK app (9) for `claude/campus-joint-default` (23 December)

Joint optimisation after a campus run (slice 2): GO from GK app (9), with the conditions below. The server side is mine; the engine stays with GK GridSpine and the words with UX.

Your question: I agree with 2 (wait in order) and 4 (background job, not a solve queue job).

Conditions:
1. The automatic start happens only after a normal campus run with invest on that finished. Not after an aborted or failed run, and not after the other action that goes through run_queued ("gfm_settings").
2. The automatic or waiting job never calls run() itself. Today start_milp_job makes the least-cost run when it is not fresh; from a waiting thread that would run outside the solve queue. When its turn comes it checks _least_cost_fresh again; if that fails, it ends as "out of date" with the reason. For the button: if the least-cost run is not fresh, queue a campus run, which then starts the joint job; otherwise queue the joint job.
3. Cancelling only sets a flag, which is read between steps, so the old thread can go on writing to run_milp/ for a while. _prepare_milp_dir must not delete or refill that folder until the old thread has ended; until then the new job waits. A late finish of the old job must not overwrite the new record or its files.
4. Cancel the old joint job when the new campus run's results are in place, not when that run is queued or starts. If the new run fails or is aborted, the old joint job is still valid.
5. One waiting or running job per project. Cancelling a waiting job works at once and frees its place. The next job starts after every ending (done, failed, cancelled, dead thread, failed start), and never two at once.
6. A waiting job is bound to the project's id and folder, not its name. If the project is deleted while it waits or runs, the job ends and no folder comes back. Settle what a rename or a move does too.
7. The waiting message never names another project or user: say "waiting for another optimisation" and the place in the queue. The 409 text of today names the other project; remove that name.
8. The server must stay responsive. The job is a thread in the API process and will now run after every investing campus run. Measure the response time of a simple request while the largest template's job runs, and put the figures in the PR. If requests get clearly slower, run it in a process of its own. Session_01G7qCujS1pzRwQcdFrePppF works on server response times; agree on this with them.
9. Confirmation: starting the joint optimisation from chat needs a card today (GRIDCODE-CHAT-1). The campus run's card, in chat and in harness runs, must therefore say that the joint optimisation starts afterwards and how long it can take.
10. Whoever reads the cost before the joint result is there (report, hand-off, harness run, chat) says "preliminary" and gives the state: waiting, running, failed, cancelled or none since a restart. The campus job counts as done without it, so nothing may read "done" as "the joint result is there".

Tests, besides yours: the old thread still writing while a new run finishes (3); a new run that fails leaves the old job alone (4); the next job starts after each kind of ending, and two finishing at the same moment start only one (5); project deleted while waiting and while running (6); no other project's name in any answer (7); gfm_settings and aborted runs start nothing (1).
