"""Read a bounded snapshot from one authorized job target."""
from __future__ import annotations

import json
import re
import secrets
import shlex
from collections import Counter
from datetime import datetime, timedelta, timezone

from dev_skills_lib import schedulers
from dev_skills_lib.lead.usage_setting import unique

UNKNOWN = "unknown"
TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
SYSTEM = re.compile(r"\b(ascend|cardinal|polaris|exx0[1-4])\b")


def _read(host, commands):
    # Keep one login and the watch's process-group timeout. A truncated section
    # or a failed pipeline can never establish that there are no duplicates.
    mark = secrets.token_hex(16)
    limit = 1024 * 1024
    script = ["set -o pipefail", 'unset "${!SQUEUE_@}" "${!SACCT_@}" "${!SINFO_@}" "${!SPRIO_@}" || exit 1',
              "export LC_ALL=C TZ=UTC0", 'user=$(id -un) || exit 1',
              '[[ -n "$user" ]] || exit 1', f"echo; echo {mark}"]
    for command in commands.values():
        script.extend([f"{{ {command}; }} 2>&1 | head -c {limit + 1}", f'printf "\\n{mark} %s\\n" "$?"'])
    try:
        lines, _ = schedulers.run(host, "\n".join(script) + "\n")
    except (OSError, schedulers.CheckFailed):
        return {}
    data = "\n".join(lines).partition(mark + "\n")[2]
    results = {}
    for key in commands:
        output, marker, data = data.partition("\n" + mark + " ")
        status, _, data = data.partition("\n")
        if marker and status == "0" and len(output) <= limit:
            results[key] = output.rstrip("\n")
    return results


def _rows(data, key, width):
    if key in data:
        rows = [line.split("|", width - 1) for line in data[key].splitlines()]
        if all(len(row) == width for row in rows):
            return rows
    return None


def _slurm_commands(account, queue, job_id):
    commands = {
        "config": """scontrol show config | awk '$1 == "ClusterName" || $1 == "PriorityType" {print $1, $3}'""",
        "association": f'sacctmgr -nP show assoc where user="$user" account={account} format=Cluster,Account,Partition',
        "mine": "squeue --me --local -a -h -t all -o '%i|%j'",
        "states": f"squeue -h -p {queue} -o '%T|%r'",
        "capacity": f"sinfo -h -p {queue} -o '%a|%t|%D|%C|%G'",
        "starts": f"sacct -X -anP -S now-1hour -r {queue} -o Start,AllocNodes,AllocCPUS,AllocTRES,State",
        "weights": "sprio -w",
    }
    if job_id:
        commands["job"] = (f'sprio --local -h -j {job_id} -u "$user" -o '
                           "'%i|%o|%r|%Y|%S|%N|%A|%B|%F|%J|%P|%Q|%T'")
    return commands


def _priority_job(data, job_id, account, queue):
    # sprio's %r is the partition name. %P is its weighted score.
    columns = ("priority", "site", "nice", "age", "assoc", "fairshare", "jobsize", "partition", "qos", "tres")
    fields = data.get("job", "").split("|")
    if len(fields) != len(columns) + 3 or fields[:3] != [job_id, account, queue]:
        return UNKNOWN
    if not all(re.fullmatch(r"-?[0-9]+", value) for value in fields[3:-1]):
        return UNKNOWN
    return dict(zip(columns, fields[3:]))


def _slurm(data, report, account, name, job_id, checked):
    queue = report["queue"]
    mine = _rows(data, "mine", 2)
    if mine is not None and all(re.fullmatch(r"\d+[\d_+.,%\[\]-]*", job) and title.strip() for job, title in mine):
        report["duplicates"] = [job for job, title in mine if title == name]
    capacity = _rows(data, "capacity", 5)
    if capacity:
        report["capacity"] = [dict(zip(("availability", "state", "nodes", "cpus", "gres"), row)) for row in capacity]
    associated = any(cluster == report["system"] and code.lower() == account.lower() and part in ("", queue)
                     for cluster, code, part in _rows(data, "association", 3) or [])
    if capacity and all(row[0] in {"down", "drain", "inact"} for row in capacity):
        report["access"] = "denied"
    elif capacity and associated and all(row[0] == "up" for row in capacity):
        report["access"] = "allowed"
    states = _rows(data, "states", 2)
    activity = report["activity"]
    if states is not None:
        activity["states"] = dict(Counter(state for state, _ in states))
        activity["pending_reasons"] = dict(Counter(reason.split(",", 1)[0] for state, reason in states
                                                  if state == "PENDING"))
    starts = _rows(data, "starts", 5)
    if starts is not None:
        since = (checked - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        sizes = Counter(f"{nodes} nodes, {cpus} CPUs, {gres}" for start, nodes, cpus, gres, state in starts
                        if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", start) and since <= start <= now
                        and re.fullmatch("[1-9][0-9]*", nodes) and state not in schedulers.SLURM_WAITING)
        activity.update(starts_last_hour=sum(sizes.values()), common_sizes=sizes.most_common(10))
    weights = data.get("weights", "").splitlines()
    valid = (len(weights) == 2 and weights[0].lstrip().startswith("JOBID")
             and weights[1].split()[:1] == ["Weights"])
    priority = {"weights": data["weights"] if valid else UNKNOWN,
                "priority_type": data.get("PriorityType", UNKNOWN)}
    if job_id:
        priority["job"] = (_priority_job(data, job_id, account, queue)
                           if job_id in report["duplicates"] else UNKNOWN)
    report["priority"] = priority


def _pbs_commands(account, queue, name, job_id, checked):
    since = (checked - timedelta(hours=1)).strftime("%Y%m%d%H%M.%S")
    commands = {
        "mine": f'qselect -u "$user" -N {name}',
        "starts": f"qselect -x -q {queue} -ts.ge.{since}",
        "allocation": f'sbank-list-allocations -r polaris -u "$user" -p {account} '
                      '-f "project balance" --no-header --no-totals --no-sys-msg --no-commas',
        "server": "qstat -Bf -F json",
        "queue": f"qstat -Qf -F json {queue}",
    }
    if job_id:
        commands["job"] = f"qstat -f -F json {shlex.quote(job_id)}"
    return commands


def _record(data, key, kind, expected=None):
    try:
        rows = json.loads(data.get(key, ""), object_pairs_hook=unique)[kind]
    except (ValueError, KeyError, TypeError, RecursionError):
        return {}
    if not isinstance(rows, dict) or len(rows) != 1 or expected and expected not in rows:
        return {}
    row = next(iter(rows.values()))
    return row if isinstance(row, dict) else {}


def _ids(data, key, pattern):
    if key in data:
        ids = data[key].split()
        if all(pattern.fullmatch(item) for item in ids):
            return ids
    return UNKNOWN


def _fields(row, names):
    if not isinstance(row, dict):
        return {}
    return {key: row[key] for key in names.split() if key in row and isinstance(row[key], (str, int, float))}


def _pbs(data, report, account, name, job_id):
    server = _record(data, "server", "Server")
    queue = _record(data, "queue", "Queue", report["queue"])
    report["duplicates"] = _ids(data, "mine", schedulers.PBS_ID)
    starts = _ids(data, "starts", schedulers.PBS_ID)
    report["activity"] = dict(states=queue.get("state_count", UNKNOWN),
                              starts_last_hour=len(starts) if starts != UNKNOWN else UNKNOWN,
                              scheduling=server.get("scheduling", UNKNOWN),
                              enabled=queue.get("enabled", UNKNOWN), started=queue.get("started", UNKNOWN))
    balance = [line.split()[1] for line in data.get("allocation", "").splitlines()
               if len(line.split()) == 2 and line.split()[0] == account
               and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", line.split()[1])]
    report["allocation_balances"] = balance or UNKNOWN
    flags = [str(report["activity"][key]).lower() for key in ("scheduling", "enabled", "started")]
    if "false" in flags:
        report["access"] = "denied"
    elif balance and all(flag == "true" for flag in flags) and all(float(b) > 0 for b in balance):
        report["access"] = "allowed"
    report["capacity"] = {key: _fields(queue.get(key) or server.get(key), "ncpus ngpus nodect mem walltime") or UNKNOWN
                          for key in ("resources_available", "resources_assigned", "resources_max")}
    resources = ("nodect ncpus ngpus walltime base_score score_boost project_priority enable_fifo fifo_factor "
                 "enable_wfp wfp_factor wfp_eligible_time_exp wfp_req_walltime_exp wfp_system_ratio_factor "
                 "total_cpus enable_backfill backfill_max backfill_factor")
    priority = dict(job_sort_formula=server.get("job_sort_formula", UNKNOWN),
                    queue=_fields(queue, "Priority queue_type route_destinations") or UNKNOWN,
                    defaults=_fields(queue.get("resources_default"), resources) or UNKNOWN)
    if job_id:
        priority["job"] = UNKNOWN
        ids = report["duplicates"] if report["duplicates"] != UNKNOWN else []
        owned = [item for item in ids if job_id in (item, item.split(".")[0])]
        job = _record(data, "job", "Jobs", owned[0]) if len(owned) == 1 else {}
        if job.get("Job_Name") == name and job.get("Account_Name") == account and job.get("queue") == report["queue"]:
            priority["job"] = _fields(job, "queue job_state Priority eligible_time accrue_type")
            priority["job"]["Resource_List"] = _fields(job.get("Resource_List"), resources)
    report["priority"] = priority


def _exx_commands(name):
    # The launch wrapper keeps job-NAME as bash's $0. Return only PIDs.
    return {
        "mine": f"""ps -u "$user" -ww -o pid=,args= | awk -v tag=job-{name} '
                    $1 !~ /^[0-9]+$/ || NF < 2 {{exit 1}}
                    {{for (i=2; i<=NF; i++) if ($i == tag) {{print $1; break}}}}
                    END {{if (!NR) exit 1}}'""",
        "cpus": "nproc", "load": "cat /proc/loadavg", "memory": "cat /proc/meminfo",
        "gpu": "nvidia-smi --query-gpu=index,memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits",
    }


def _exx(data, report):
    report["duplicates"] = _ids(data, "mine", schedulers.PROCESS_ID)
    report["access"] = "allowed" if report["identity"] == "match" else UNKNOWN
    cpus = data.get("cpus", "")
    load = re.match(r"(\d+(?:\.\d+)?) ", data.get("load", ""))
    memory = re.search(r"^MemAvailable:\s+(\d+) kB", data.get("memory", ""), re.M)
    gpus = []
    for row in data.get("gpu", "").splitlines():
        if not re.fullmatch(r"\d+(?:, *\d+){3}", row):
            gpus = []
            break
        gpus.append(dict(zip(("index", "used_mib", "total_mib", "busy_percent"), map(int, row.split(",")))))
    report["capacity"] = dict(cpus=int(cpus) if cpus.isdecimal() else UNKNOWN, gpus=gpus or UNKNOWN,
                              load_1m=float(load[1]) if load else UNKNOWN,
                              memory_available_kib=int(memory[1]) if memory else UNKNOWN)


def probe(system, account, queue, name, host=None, job_id=None):
    """Check one target. The caller must check the project system list first."""
    if not SYSTEM.fullmatch(system) or not TOKEN.fullmatch(name):
        raise ValueError("invalid system or job name")
    if host and not re.fullmatch(r"[\w][\w.@-]*", host):
        raise ValueError("invalid SSH host")
    exx = system.startswith("exx")
    if exx and (account or queue or job_id):
        raise ValueError("EXX does not use a queue, account or scheduler ID")
    if not exx and (not TOKEN.fullmatch(account or "") or not TOKEN.fullmatch(queue or "")):
        raise ValueError("supply a valid account and queue")
    pbs = system == "polaris"
    if job_id and not (schedulers.PBS_ID if pbs else schedulers.SLURM_ID).fullmatch(job_id):
        raise ValueError("invalid job ID")
    checked = datetime.now(timezone.utc)
    report = dict(checked_at=checked.isoformat(), system=system, queue=queue, access=UNKNOWN, duplicates=UNKNOWN,
                  activity={"states": UNKNOWN, "starts_last_hour": UNKNOWN}, capacity=UNKNOWN, priority=UNKNOWN)
    if exx:
        commands = _exx_commands(name)
    elif pbs:
        commands = _pbs_commands(account, queue, name, job_id, checked)
    else:
        commands = _slurm_commands(account, queue, job_id)
    data = _read(host, {"hostname": "hostname -f", **commands})
    hostname = data.get("hostname", "")
    report["hostname"] = hostname if TOKEN.fullmatch(hostname) else UNKNOWN
    data.update(re.findall(r"^(ClusterName|PriorityType) ([\w/-]+)$", data.get("config", ""), re.M))
    targets = set(SYSTEM.findall(report["hostname"].lower()))
    if "ClusterName" in data:
        targets.add(data["ClusterName"].lower())
    report["identity"] = ("match" if targets == {system} else "mismatch") if targets else UNKNOWN
    if exx:
        _exx(data, report)
    elif pbs:
        _pbs(data, report, account, name, job_id)
    else:
        _slurm(data, report, account, name, job_id, checked)
    return report
