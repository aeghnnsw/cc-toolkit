# Choosing a system

Facility guides checked 2026-12-31. Check the current limits and notices
when they affect the decision. Keep incidents out of the project system list.

## EXX

The lab reports eight A5000 GPUs on each of exx01 through exx04. A quick
diagnostic with ready inputs can finish here before a cluster job starts.
Check load, memory, GPU use and existing signups. CPU work needs no GPU.
Confirm a free slot for the full run, then start directly. See
[private signup](job-launch.md#exx). A low load alone gives no permission.

## OSC Slurm

- [Cardinal](https://www.osc.edu/resources/technical_support/supercomputers/cardinal)
  has 96 usable cores on a regular CPU node. Use the CPU partition for
  memory or CPU work that would crowd EXX. Each GPU node has four H100s.
  [Partial requests and short tests](https://www.osc.edu/resources/technical_support/supercomputers/cardinal/batch_limit_rules)
  can use fewer resources. Use `debug` for code tests under an hour.
- [Ascend](https://www.osc.edu/resources/technical_support/supercomputers/ascend)
  has two or three 40 GB A100s on nextgen nodes and four 80 GB A100s on
  quad nodes. Check [partition rules](https://www.osc.edu/resources/technical_support/supercomputers/ascend/batch_limit_rules)
  for GPU memory, CPU requests and short tests in `debug-nextgen` or
  `debug-quad`.

Check the [account and limits](https://www.osc.edu/supercomputing/batch-processing-at-osc/scheduling-policies-and-limits).
Use [osc-seff](https://www.osc.edu/book/export/html/5148) after a pilot.
For an unusual wait, compare eligible reasons, recent starts of comparable
size, partition state, [notices](https://www.osc.edu/resources/system-status)
and changes in backfill timeouts from `sdiag` if available. Counts can
cover other users and accounts. A single cumulative count proves little.
If Ascend shows no progress for work like yours and Cardinal keeps
starting it, choose Cardinal when it fits, even with no idle GPUs.

## ALCF Polaris PBS

[Polaris](https://docs.alcf.anl.gov/polaris/) allocates whole nodes.
Each has 32 physical CPU cores and four A100 GPUs. Check GPU affinity,
communication time and scaling before expanding to many nodes.
Compare useful work per node hour and [remaining allocation](https://docs.alcf.anl.gov/account-project-management/allocation-management/allocation-management/).
Exclude Polaris when the project lacks access.

Check [routing, score accrual and time limits](https://docs.alcf.anl.gov/polaris/running-jobs/).
At the date above, `debug` took one or two nodes for up to an hour.
The `prod` queue routed requests for 10–496 nodes by size and time.
Check the destination queue for starts. A routing queue can have none.
A negative balance can mean lower backfill priority. Check the project's
eligibility. Request required filesystems and node count in the PBS
script. Use preemptable capacity only if interruption is acceptable.
