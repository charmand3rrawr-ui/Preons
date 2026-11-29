"""Find the graphics cards on this computer and pick the best one for mining.

OpenCL is what the miner actually uses, so it is asked first; each OpenCL
device gets a `platform:device` id the miner accepts with --device. When
OpenCL is not available yet (pyopencl missing or no driver), the operating
system is asked instead, so the guide can still say which card is there and
what driver to install.
"""

import json
import platform
import re
import shutil
import subprocess

VENDORS = [("nvidia", "NVIDIA"), ("geforce", "NVIDIA"), ("quadro", "NVIDIA"), ("rtx", "NVIDIA"),
           ("amd", "AMD"), ("radeon", "AMD"), ("advanced micro", "AMD"),
           ("intel", "Intel"), ("apple", "Apple"), ("m1", "Apple"), ("m2", "Apple"), ("m3", "Apple"), ("m4", "Apple")]
DRIVER_HINT = {
    "NVIDIA": "Install the latest NVIDIA driver (it includes OpenCL): https://www.nvidia.com/drivers",
    "AMD": "Install AMD Software / ROCm (includes OpenCL): https://www.amd.com/support",
    "Intel": "Install the Intel graphics driver with OpenCL (Linux: intel-opencl-icd).",
    "Apple": "OpenCL ships with macOS; no extra driver is needed.",
}


def vendor_of(name):
    low = name.lower()
    for key, vendor in VENDORS:
        if key in low:
            return vendor
    return "Other"


def _run(cmd, timeout=8):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def opencl_devices():
    """Devices visible to OpenCL, or (None, reason) if OpenCL is unusable."""
    try:
        import pyopencl as cl
    except ImportError:
        return None, "pyopencl is not installed"
    out = []
    try:
        for pi, p in enumerate(cl.get_platforms()):
            for di, d in enumerate(p.get_devices()):
                is_gpu = bool(d.type & cl.device_type.GPU)
                out.append({
                    "id": f"{pi}:{di}", "name": d.name.strip(), "platform": p.name.strip(),
                    "kind": "GPU" if is_gpu else ("CPU" if d.type & cl.device_type.CPU else "Accelerator"),
                    "memory_mb": int(d.global_mem_size // (1 << 20)),
                    "compute_units": int(d.max_compute_units),
                    "clock_mhz": int(getattr(d, "max_clock_frequency", 0) or 0),
                    "vendor": vendor_of(d.name + " " + d.vendor),
                })
    except Exception as e:  # cl raises LogicError when no ICD is installed
        return None, f"no OpenCL driver found ({e.__class__.__name__})"
    return out, None


def system_gpus():
    """Graphics adapters reported by the operating system (no OpenCL needed)."""
    gpus = []
    if shutil.which("nvidia-smi"):
        for line in _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]).splitlines():
            parts = [x.strip() for x in line.split(",")]
            if parts and parts[0]:
                gpus.append({"name": parts[0], "memory_mb": int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None})
    system = platform.system()
    if system == "Windows":
        raw = _run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json"])
        try:
            items = json.loads(raw) if raw.strip() else []
            for it in items if isinstance(items, list) else [items]:
                ram = it.get("AdapterRAM")
                gpus.append({"name": it.get("Name", "").strip(), "memory_mb": int(ram) >> 20 if ram else None})
        except ValueError:
            pass
    elif system == "Darwin":
        try:
            data = json.loads(_run(["system_profiler", "SPDisplaysDataType", "-json"]) or "{}")
            for it in data.get("SPDisplaysDataType", []):
                gpus.append({"name": it.get("sppci_model") or it.get("_name", "GPU"), "memory_mb": None})
        except ValueError:
            pass
    elif shutil.which("lspci"):
        for line in _run(["lspci"]).splitlines():
            if re.search(r"VGA|3D controller|Display controller", line):
                gpus.append({"name": line.split(":", 2)[-1].strip(), "memory_mb": None})
    seen, unique = set(), []
    for g in gpus:
        key = g["name"].lower()
        if g["name"] and not any(key in s or s in key for s in seen):
            seen.add(key)
            g["vendor"] = vendor_of(g["name"])
            unique.append(g)
    return unique


def score(dev):
    """Higher is better: discrete GPUs first, then by compute units x clock, then memory."""
    rank = {"NVIDIA": 3, "AMD": 3, "Apple": 2, "Intel": 1}.get(dev.get("vendor"), 0)
    is_gpu = 1 if dev.get("kind", "GPU") == "GPU" else 0
    return (is_gpu, rank, (dev.get("compute_units") or 0) * (dev.get("clock_mhz") or 1), dev.get("memory_mb") or 0)


def detect():
    """Summary used by the launcher's gear check."""
    cl_devs, cl_problem = opencl_devices()
    sys_gpus = system_gpus()
    best = max(cl_devs, key=score) if cl_devs else None
    result = {"opencl": cl_devs or [], "opencl_problem": cl_problem, "system": sys_gpus,
              "best": best, "ready": best is not None}
    if best is None:
        vendor = sys_gpus[0]["vendor"] if sys_gpus else None
        result["advice"] = (DRIVER_HINT.get(vendor) if cl_problem and "driver" in cl_problem
                            else "The launcher will install pyopencl for you." if cl_problem
                            else "No OpenCL device found.")
    elif best["kind"] != "GPU":
        result["advice"] = "No graphics card is visible to OpenCL, so mining will use the processor (slower)."
    return result


if __name__ == "__main__":
    print(json.dumps(detect(), indent=2))
