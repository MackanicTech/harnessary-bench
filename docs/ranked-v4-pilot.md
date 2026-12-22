# Ranked v4 pilot

The [RTX 5090 standings](ranked-v4-standings.md) use the full [revision 4 panel](#mixed-calibration-panel).
The pilot runs from a source checkout with Python 3.10+ and Node.js 22.12+.
It writes results locally. The standard ranked command and the 0.1.6 kit use Ranked v2.

## Run the current panel

From the repository root, validate the frozen manifest and run the offline tests.

~~~sh
python runner/ranked_panel_v4_folds.py --revision 4 plan
node --test --test-concurrency=1 tests/ranked-v4*.test.mjs
~~~

For one first pass, start an OpenAI-compatible model server on loopback.
Set a 32,768-token context, leave reasoning to the server and use the server's
model identifier and port in this command. Choose a new output file for each pass.

~~~sh
python runner/ranked_panel_v4_folds.py --revision 4 run --model MODEL --port 8000 --output v4-first-pass.json
~~~

Omitting `--fold` runs all 160 cases. The runner uses temperature zero,
two warmups per task and an 8,192-token output limit per turn. The
[temperature 1.0 follow-ups](ranked-v4-standings.md#comparison-design)
changed the temperature at the server boundary. For Glimmer 128K we also
set top-p to 0.95 and top-k to 64 at that boundary, including for warmups,
and allocated 131,072 tokens on the server. The default command reproduces
the first-pass request settings. The earlier revisions below document the
development of the panel.

## First revision and workload

The full panel uses 16 pairs in each of five tasks. A pair changes one fact that changes the correct decision. Within each task, cases have a fixed shuffled order and start with empty conversation history. Each of the four scenario families contributes four pairs per task. The short pilot selects one predetermined pair per family and exercises one lookup pair in each workflow. It covers 40 cases and can use at most 44 measured turns.

| Per model load | December 21 v3 | Full v4 candidate |
|---|---:|---:|
| Cases | 160 | 160 |
| Maximum measured requests | 176 | 176 |
| Warmups | 10 | 10 |
| Maximum tokens per turn, including reasoning | 8,192 | 8,192 |
| UTF-8 request bytes with reference replies | 302,668 | 200,796 |
| Largest reference request in bytes | 2,316 | 1,483 |

The [manifest](../registry/ranked-panel-v4-pilot.json) pins the earlier registry digest and reference workload. Measurements use compact OpenAI-compatible request bodies, model ID `local-fixture`, full message history and any tool schemas. Warmups are counted separately. The runner rejects increases to reference workload limits. A 100-token brevity request is advisory. Changes to actual generation length or server behavior can still increase wall time.

- **Coding** asks for five repair choices across three Python modules and the integer list returned by a probe. Each case checks 1,024 possible repairs against trusted regression inputs. A model never supplies executable code.
- **Scheduling** repairs a four-job plan under crew spacing, precedence, closures and locked appointments. A failed assignment must defer the entire change.
- **Evidence** applies dated notices and revocations at two cutoffs, then checks both awards and their sources.
- **Inventory** packs five orders across two depots with a rush order, linked choices and at most one paid transfer.
- **Dispatch** inserts an urgent delivery into one of two routes. The same plan has to work for a clear departure and either van leaving late. The worst cost takes priority over the clear cost.

For scheduling and inventory, eight cases per task withhold one field until the model requests a refresh. This candidate tests JSON decisions through text messages. It does not measure native function-calling compatibility. Only an exact request reveals the result. Every other case takes one turn. Each scored turn ends in a single JSON object. Extra keys, incorrect types, duplicate keys, explanations, fences, cutoffs and wrong actions earn no credit. No retries. The coding edit string has no separators and payment values are integers. Some valid-looking formatting variants still fail exact comparison. Check these separately when calibrating the instructions.

## Running the first revision

From the repository root, preview the pinned budgets and test every case with a simulated model.

~~~sh
python runner/ranked_panel_v4.py plan
node --test --test-concurrency=1 tests/ranked-v4*.test.mjs
~~~

For one measurement, use an already running OpenAI-compatible server on loopback with its model ID and port. Reserve the machine for that server. The command runs one load and leaves server management to the caller. Supply a new path each time. Omit `--pilot` for all 160 cases.

~~~sh
python runner/ranked_panel_v4.py run --pilot --model MODEL --port 8000 --output pass.json
~~~

Two warmups per task precede measurement. Temperature is zero and reasoning follows the server. Elapsed case time includes follow-ups and scoring. An API failure interrupts the pass without producing a complete result. Capture server startup and shutdown times separately.

For offline calibration, export first turns and replay private replies. The prompts omit IDs, pair links, expected actions, hidden observations and answers. Use a fresh context per file. A controller must compare the returned request with the case's required action before supplying a second turn. Save the raw assistant text in an array per file number, for example `{"01":["{\"example\":1}"]}` with all remaining cases included. A failed lookup ends the case. The grader rejects missing or surplus turns and never reports inference timings for transcripts.

~~~sh
python runner/ranked_panel_v4.py prompts --pilot --output blind
python runner/ranked_panel_v4.py grade --pilot --model MODEL --responses responses.json --output pilot.json
~~~

Each pair counts only when both cases pass. Strict score is the equal-weight mean of the five task pair percentages. Keep the case counts and failure breakdown alongside it. A pilot has four pairs per task, so a single pair moves the overall score by five points. A single load or transcript is calibration evidence only.

## Later revisions

The [second manifest](../registry/ranked-panel-v4-pilot-r2.json) freezes new cases, the same strict scorer, and four disjoint samples of 20 pairs. For calibration, select the first sample before testing and reserve the other samples. Each covers every scenario, including one refresh pair per workflow and one scheduling pair with a deferral. Aiming for roughly half the pairs solved by a reference model is a design goal. It never affects scoring.

The second panel adds six-site Python repairs with stateful traces, five-job scheduling with travel and handoffs, effective dates and nested reversals in benefits decisions, and two deliveries linked by a clearance time across vans. Inventory uses new inputs with its original rules. The full panel needs 220,655 reference request bytes, at most 1,514 in one request. Case, turn and completion limits match the first revision.

The [third manifest](../registry/ranked-panel-v4-pilot-r3.json) keeps that sampling design and scoring rule. The new coding problems feed a trace into a second run. Scheduling now assigns six jobs with a shared instrument, and each feasible case has a close alternative. Evidence requires recalculating two claims against a household limit. Inventory and dispatch use the same rules as revision 2 with fresh inputs.

The third panel uses 243,785 reference request bytes, at most 1,621 in one request, and 7,336 reference answer bytes. The v3 guard still applies to all seven workload dimensions. These byte totals cannot predict reasoning tokens or elapsed time.

## Mixed calibration panel

The [fourth manifest](../registry/ranked-panel-v4-pilot-r4.json) freezes a balanced mix of the two preceding designs. It uses every pair in folds 2 and 3 of revisions 2 and 3 exactly once. Both initial calibration samples (fold 1) and both final reserves (fold 4) are excluded. Each new fold takes alternating scenario positions from the two sources, with the complementary positions in the next fold. Each task has two pairs from each source in every sample. Coding covers eight families across the full panel. In the three tasks with different instructions the shared brevity request comes first. Original rules, inputs, answers and lookup steps stay together. No model scores enter the selection.

The mixed panel still uses 160 cases, up to 176 measured requests, 10 warmups and at most 8,192 completion tokens per turn. It has 232,450 reference request bytes, a peak of 1,623 bytes and 7,102 reference answer bytes. These are workload bounds for the reference conversation. Measure real elapsed time before promotion.

To replay earlier candidates, use `--revision 2` or `--revision 3` with separate paths. Adding a revision changes the shared adapter hash. Earlier panel and scorer hashes remain fixed.

~~~sh
python runner/ranked_panel_v4_folds.py --revision 4 plan
python runner/ranked_panel_v4_folds.py --revision 4 prompts --fold 1 --output blind-r4
python runner/ranked_panel_v4_folds.py --revision 4 grade --fold 1 --model MODEL --responses replies-r4.json --output result-r4.json
python runner/ranked_panel_v4_folds.py --revision 4 run --fold 1 --model MODEL --port 8000 --output load-r4.json
~~~

Omit `--fold` for one load of the whole panel. Individual folds have their own warmups and use file numbers 01 through 40. Keep the selected revision, fold number and transcript together. Never pool different revisions.

## Before promoting the pilot into the standard kit

Review prompt clarity and answer keys independently. Use three fresh loads of the full panel with matching hardware, models, reasoning, context and server settings on both versions. Compare wall time including startup, warmups and shutdown, output tokens, cutoffs, pair stability and frequency of tool failures. Preserve seeds and score identities for completed runs. Freeze a new revision for prompt, budget or scoring changes. Standard kit integration and report submission require separate verification and release work.
