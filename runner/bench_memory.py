"""Opt-in, local single-server sampling around an unchanged comparison pass."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import threading


def add_commands(commands):
    cmd = commands.add_parser("memory", help="Sample one local server during a paired or ranked run",
        description="Example: memory --kind ram --pid 123 --context-tokens 16384 paired run "
                    "--task coding --depth standard --port 8080 --model MODEL --report pass.json")
    cmd.add_argument("--kind", choices=("ram", "vram", "unified"), required=True,
                     help="Declare CPU only, single NVIDIA GPU (no offload), or Apple silicon")
    cmd.add_argument("--pid", type=int, required=True, help="PID of the model server, not the benchmark client")
    cmd.add_argument("--context-tokens", type=int, required=True, help="Configured server context per slot")
    cmd.add_argument("run", nargs=argparse.REMAINDER, help="paired run ... or ranked run ...")


def windows_rss(pid):
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    ("peak", ctypes.c_size_t), ("working", ctypes.c_size_t),
                    ("other", ctypes.c_size_t * 6)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    query = kernel.K32GetProcessMemoryInfo
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not query(handle, ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.working
    finally:
        kernel.CloseHandle(handle)


def apple_footprint(pid):
    # Darwin rusage_info_v0, including Metal allocations charged to the process.
    class Usage(ctypes.Structure):
        _fields_ = [("uuid", ctypes.c_ubyte * 16), ("counters", ctypes.c_uint64 * 7),
                    ("footprint", ctypes.c_uint64), ("times", ctypes.c_uint64 * 2)]
    usage = Usage()
    if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(pid, 0, ctypes.byref(usage)):
        raise ValueError("Unable to read the server's physical footprint")
    return usage.footprint


def gpu_bytes(pid):
    try:
        return query_gpu(pid)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("NVIDIA process query timed out") from exc


def query_gpu(pid):
    result = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_gpu_memory",
                             "--format=csv,noheader,nounits"], timeout=4,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    rows = [line.split(",") for line in result.stdout.splitlines()]
    matches = [row[1].strip() for row in rows if len(row) == 2 and row[0].strip() == str(pid)]
    if result.returncode or len(matches) != 1 or not matches[0].isdigit():
        raise ValueError("Expected one NVIDIA compute device with per-process memory reporting")
    return int(matches[0]) * 1048576


def reader(kind, pid):
    if kind == "vram":
        return "nvidia-process-v1", lambda: gpu_bytes(pid)
    if kind == "ram" and sys.platform == "win32":
        return "windows-working-set-v1", lambda: windows_rss(pid)
    if kind == "ram" and sys.platform == "linux":
        page = os.sysconf("SC_PAGE_SIZE")
        return "linux-rss-v1", lambda: int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * page
    if kind == "unified" and sys.platform == "darwin" and platform.machine() == "arm64":
        return "apple-footprint-v1", lambda: apple_footprint(pid)
    raise ValueError("Use RAM on Linux or Windows, VRAM on NVIDIA, or unified memory on Apple silicon")


def observe(read, run):
    stop = threading.Event()
    samples = 0
    peak = 0
    errors = []

    def sample():
        nonlocal samples, peak
        size = read()
        if not isinstance(size, int) or size <= 0:
            raise ValueError("Memory not available for this PID")
        samples += 1
        peak = max(size, peak)

    def poll():
        try:
            while not stop.wait(0.25):
                sample()
        except Exception as exc:
            errors.append(exc)

    sample()
    thread = threading.Thread(target=poll, daemon=True)
    thread.start()
    try:
        status = run()
    finally:
        stop.set()
        thread.join()
    if status:
        raise ValueError("Pass did not finish successfully. No memory record written.")
    if errors:
        raise ValueError("Server measurement failed during the pass. No memory record written.") from errors[0]
    sample()
    return dict(samples=samples, peakMiB=(peak + 1048575) // 1048576)


def execute(args, parser, execute_pass):
    if not 0 < args.pid < 2**31 or args.pid == os.getpid() or not 1 <= args.context_tokens <= 2**24:
        raise ValueError("Supply a valid server PID and context size")
    if args.run[:2] not in (["paired", "run"], ["ranked", "run"]):
        raise ValueError("Follow the memory options with paired run or ranked run")
    command = parser.parse_args(args.run)
    if command.command == "paired":
        if (command.answers or command.depth != "standard" or command.repeats != 1
                or command.max_tokens not in (None, 4096) or len(command.task or []) != 1):
            raise ValueError("Choose a single Standard loopback task with the reference settings")
        path = command.report
    else:
        path = command.output
    if not path or path.exists():
        raise ValueError("Choose a fresh explicit --report or --output path")
    companion = Path(str(path) + ".memory.json")
    if companion.exists():
        raise ValueError("Memory report already exists")
    method, read = reader(args.kind, args.pid)
    summary = observe(read, lambda: execute_pass(command))
    data = path.read_bytes()
    if json.loads(data).get("stopped"):
        raise ValueError("Stopped pass cannot produce a memory report")
    record = dict(format="harnessary-memory-pass-v1", kind=args.kind, method=method,
                  contextTokens=args.context_tokens, reportSha256=hashlib.sha256(data).hexdigest(), **summary)
    with companion.open("x", encoding="utf8") as output:
        json.dump(record, output, allow_nan=False)
    print(f"Sampled peak {summary['peakMiB']} MiB ({method}). Local only: {companion}")
    return 0
