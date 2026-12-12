# Harnessary Bench 0.1.2

The new three-pass protocol measures whether a stack gets both sides of a
changed scenario right. It also includes a separate science test drawn from
[AI2 ARC-Challenge](https://huggingface.co/datasets/allenai/ai2_arc).
Each task has its own standings. The release adds core 0.5.0, verification
rules 0.1.1 and portable kit 3.2.2. It accepts matching 0.1.1 measurements.
Earlier single runs, Quick checks and local reports keep their original meaning.

## Run the comparison

1. Freeze the stack, model, server flags and order before testing. Use
   fully local execution, an idle check before loading, a single server and
   one request at a time. Declare the model component as `model` with its
   `config.apiModel` set to the endpoint model ID. Keep the same stack file
   across passes. The combiner adds the client component.
2. Run three rounds. Rotate the starting stack by one third of the list
   each round. Reload each stack once per round. After the endpoint is ready,
   send two unmeasured chat requests at temperature zero, 256 tokens maximum.
   Use “Reply with the word ready.” and “What is 5 + 3? Give only the number.”
3. For each load, run one report per task. The reference order is ARC, coding,
   evidence, inventory, reschedule, dispatch. Rotate the first task by two
   positions each round. Keep all attempts. Never substitute a better pass.
   Use separate output directories for each stack and each round.

For example, with an installed CLI and a model served on port 8000, run this
once per load from that round's output directory.

```sh
for task in coding evidence inventory reschedule dispatch; do
  harnessary paired run --task "$task" --depth standard --max-tokens 4096 \
    --port 8000 --model MODEL_ID --report "$task.json"
done
```

Use the public checkout with the optional ARC dependencies for the additional
science test. Download the [pinned test file](https://huggingface.co/datasets/allenai/ai2_arc/resolve/210d026faf9955653af8916fad021475a3f00453/ARC-Challenge/test-00000-of-00001.parquet).
The adapter checks its digest before decoding. Move this command to the
appropriate position for each round.

```sh
python3 "$BENCH/runner/harnessary.py" arc-run --stack ../stack.json \
  --model-component model --api-model MODEL_ID --endpoint http://127.0.0.1:8000/v1 \
  --dataset ../challenge.parquet --split ARC-Challenge --offset 0 --count 64 \
  --max-tokens 1024 --timeout 60 --output arc-challenge.json
```

## Check one task

From the folder containing the stack and three output directories, set
`BENCH` to the public checkout. Use Node.js 22.12 or later. The six task
names are `coding`, `evidence`, `inventory`, `reschedule`, `dispatch` and
`arc-challenge`. Combining declares that you followed the load, warmup and
rotation procedure. A report alone cannot prove that procedure.

```sh
node "$BENCH/bin/harnessary-combine.mjs" coding stack.json result.json \
  round-1/coding.json round-2/coding.json round-3/coding.json
node "$BENCH/bin/harnessary-verify.mjs" result.json
```

Neither command uploads anything. Review the entire stack and result before
an explicit submission. Keep the original reports and any failed attempts.

## How to read the scores

- Each paired task uses the reference Standard set with 16 distinct pairs.
  For each pass, both sides must pass strictly in the same pass. The primary
  score averages the three pair percentages. Strict case success and answer
  correctness use the 32 individual cases. Recognized formatting failures
  can earn content credit only. Length limits and invalid outputs stay in
  the denominator. Keep all three scores separate.
- ARC uses test rows 0 through 63 in file order. The primary score averages
  three strict single-letter exact-choice percentages. Invalid answers count
  as misses. This public subset covers 64 of 1,172 questions. It cannot be
  compared with the full test or likelihood-based ARC results. ARC data
  retains [CC BY-SA 4.0 and upstream attribution](../THIRD_PARTY_NOTICES.md).
- Each case time includes the client's whole exchange, including all turns
  for booking. Report the median of the three pass means in seconds. The
  score range in percentage points and time range in seconds each show the
  maximum minus minimum. Repeats measure stability on the same sample.
- A missing case, interrupted run, server failure or changed settings leave
  that stack and task unranked. Report these gaps alongside standings.
  The evidence checks recompute metrics from retained statuses and timings,
  and check ARC choices against pinned answers. Paired model text is excluded.
  The checks cannot establish execution, hardware or truth of reported grades.
