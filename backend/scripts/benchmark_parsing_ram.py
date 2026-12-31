from __future__ import annotations

import argparse
import ctypes
import gc
import json
import math
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
VPS_TOTAL_RAM_MB = 8192.0
DEFAULT_MAX_PEAK_MB = 1024.0
BENCHMARK_SYNTHETIC_SALT = "synthetic-vps-ram-benchmark-salt-2026"
BENCHMARK_OCR_LANGUAGES = "eng+swa"
BENCHMARK_OCR_DPI = 200
BENCHMARK_MAX_PDF_PAGES = 25
BENCHMARK_MAX_OCR_PIXELS = 25_000_000

_FORMAT_TO_MIME: dict[str, str] = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


def _ensure_backend_on_sys_path() -> None:
    backend_dir_str = str(BACKEND_DIR)
    if backend_dir_str not in sys.path:
        sys.path.insert(0, backend_dir_str)


def resolve_synthetic_dir() -> Path:
    candidates = (
        BACKEND_DIR / "fixtures" / "synthetic",
        BACKEND_DIR.parent / "fixtures" / "synthetic",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not locate fixtures/synthetic in any of: {[str(path) for path in candidates]}"
    )


def _read_rss_usage_mb() -> tuple[float, float]:
    if os.name == "posix":
        import resource

        divisor = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
        self_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor
        child_mb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / divisor
        return round(self_mb, 2), round(child_mb, 2)

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_ProcessMemoryCounters),
        ctypes.c_ulong,
    ]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    process_handle = kernel32.GetCurrentProcess()
    if not psapi.GetProcessMemoryInfo(process_handle, ctypes.byref(counters), counters.cb):
        raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
    return round(counters.PeakWorkingSetSize / (1024.0 * 1024.0), 2), 0.0


@dataclass(slots=True)
class FormatBenchmarkResult:
    filename: str
    file_format: str
    size_kb: float
    parser_used: str
    ocr_engine: str | None
    duration_ms: float
    self_peak_rss_mb: float
    child_peak_rss_mb: float
    peak_rss_mb: float
    total_redactions: int
    lab_hashes_generated: int
    redaction_counts: dict[str, int]


def benchmark_single_report(
    report_path: Path,
    *,
    file_format: str,
    salt: str = BENCHMARK_SYNTHETIC_SALT,
) -> FormatBenchmarkResult:
    _ensure_backend_on_sys_path()
    from app.services.llm.guard import assert_text_only_payload
    from app.services.parsing import TesseractOCREngine, parse_document
    from app.services.pii import scrub_document

    raw_bytes = report_path.read_bytes()
    size_kb = round(len(raw_bytes) / 1024.0, 2)
    content_type = _FORMAT_TO_MIME.get(file_format.lower())
    ocr_engine = TesseractOCREngine(languages=BENCHMARK_OCR_LANGUAGES)

    started = time.perf_counter()
    parsed = parse_document(
        raw_bytes,
        filename=report_path.name,
        content_type=content_type,
        max_pdf_pages=BENCHMARK_MAX_PDF_PAGES,
        max_ocr_pixels=BENCHMARK_MAX_OCR_PIXELS,
        ocr_dpi=BENCHMARK_OCR_DPI,
        ocr_engine=ocr_engine,
    )
    del raw_bytes
    scrubbed = scrub_document(parsed, salt=salt)
    assert_text_only_payload(scrubbed.scrubbed_text)
    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)

    self_peak_mb, child_peak_mb = _read_rss_usage_mb()
    # Sum self and child peak RSS as a conservative bound while Tesseract runs alongside Python.
    combined_peak_mb = round(self_peak_mb + child_peak_mb, 2)

    result = FormatBenchmarkResult(
        filename=report_path.name,
        file_format=file_format,
        size_kb=size_kb,
        parser_used=parsed.parser_used,
        ocr_engine=parsed.ocr_engine,
        duration_ms=duration_ms,
        self_peak_rss_mb=self_peak_mb,
        child_peak_rss_mb=child_peak_mb,
        peak_rss_mb=combined_peak_mb,
        total_redactions=scrubbed.total_redactions,
        lab_hashes_generated=scrubbed.lab_hashes_generated,
        redaction_counts=dict(scrubbed.redaction_counts),
    )
    del parsed, scrubbed
    gc.collect()
    return result


def _benchmark_single_report_isolated(
    report_path: Path,
    *,
    file_format: str,
) -> FormatBenchmarkResult:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--single-file",
        str(report_path),
        "--single-format",
        file_format,
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(BACKEND_DIR),
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"Isolated benchmark failed for {report_path.name} (exit {completed.returncode}): "
            f"{completed.stderr.strip()}"
        )
    payload = json.loads(completed.stdout)
    return FormatBenchmarkResult(**payload)


def load_synthetic_report_specs(synthetic_dir: Path | None = None) -> list[tuple[Path, str]]:
    resolved_dir = synthetic_dir or resolve_synthetic_dir()
    ground_truth_path = resolved_dir / "ground_truth.json"
    ground_truth = json.loads(ground_truth_path.read_text(encoding="utf-8"))
    specs: list[tuple[Path, str]] = []
    for entry in ground_truth["reports"]:
        report_path = resolved_dir / entry["relative_path"]
        specs.append((report_path, str(entry["format"])))
    return specs


def run_benchmark(
    *,
    synthetic_dir: Path | None = None,
    mode: str = "isolated",
) -> dict[str, Any]:
    if mode not in {"isolated", "sequential"}:
        raise ValueError("Benchmark mode must be 'isolated' or 'sequential'.")

    report_specs = load_synthetic_report_specs(synthetic_dir)
    results: list[FormatBenchmarkResult] = []
    total_started = time.perf_counter()

    for report_path, file_format in report_specs:
        if mode == "isolated":
            entry_result = _benchmark_single_report_isolated(report_path, file_format=file_format)
        else:
            entry_result = benchmark_single_report(report_path, file_format=file_format)
        results.append(entry_result)

    total_wall_ms = round((time.perf_counter() - total_started) * 1000.0, 2)
    overall_peak_mb = max((entry.peak_rss_mb for entry in results), default=0.0)
    headroom_mb = round(VPS_TOTAL_RAM_MB - overall_peak_mb, 2)
    vps_ram_pct = round((overall_peak_mb / VPS_TOTAL_RAM_MB) * 100.0, 2)

    return {
        "mode": mode,
        "report_count": len(results),
        "vps_total_ram_mb": VPS_TOTAL_RAM_MB,
        "overall_peak_rss_mb": overall_peak_mb,
        "vps_ram_utilization_pct": vps_ram_pct,
        "vps_headroom_mb": headroom_mb,
        "total_duration_ms": round(sum(entry.duration_ms for entry in results), 2),
        "total_wall_ms": total_wall_ms,
        "reports": [asdict(entry) for entry in results],
    }


def format_benchmark_table(summary: dict[str, Any], *, max_peak_mb: float) -> str:
    headers = (
        "Report",
        "Size(KB)",
        "Parser / OCR",
        "Time(ms)",
        "Self(MB)",
        "Child(MB)",
        "Peak(MB)",
        "Redactions",
    )
    rows: list[tuple[str, ...]] = []
    for item in summary["reports"]:
        ocr_label = item["ocr_engine"] or "none"
        parser_label = f"{item['parser_used']} / {ocr_label}"
        counts = item["redaction_counts"]
        breakdown_parts = [
            f"P:{counts.get('person', 0)}",
            f"Ph:{counts.get('phone', 0)}",
            f"L:{counts.get('lab_number', 0)}",
        ]
        for key, label in (("email", "E"), ("id_number", "ID"), ("address", "Addr")):
            if counts.get(key, 0):
                breakdown_parts.append(f"{label}:{counts[key]}")
        redaction_label = f"{item['total_redactions']} ({' '.join(breakdown_parts)})"
        rows.append(
            (
                str(item["filename"]),
                f"{item['size_kb']:.2f}",
                parser_label,
                f"{item['duration_ms']:.1f}",
                f"{item['self_peak_rss_mb']:.1f}",
                f"{item['child_peak_rss_mb']:.1f}",
                f"{item['peak_rss_mb']:.1f}",
                redaction_label,
            )
        )

    widths = [
        max([len(headers[col_idx]), *(len(row[col_idx]) for row in rows)])
        for col_idx in range(len(headers))
    ]
    right_aligned = {1, 3, 4, 5, 6}

    def _format_row(values: tuple[str, ...]) -> str:
        formatted = []
        for idx, value in enumerate(values):
            if idx in right_aligned:
                formatted.append(value.rjust(widths[idx]))
            else:
                formatted.append(value.ljust(widths[idx]))
        return " | ".join(formatted)

    divider = "-+-".join("-" * width for width in widths)
    overall_peak = float(summary["overall_peak_rss_mb"])
    within_limit = overall_peak <= max_peak_mb
    status_label = "PASS" if within_limit else "FAIL"

    lines = [
        f"AfyaCity Week 3 Parsing, OCR & PII Scrubbing Benchmark (mode={summary['mode']})",
        _format_row(headers),
        divider,
        *(_format_row(row) for row in rows),
        divider,
        (
            f"Reports processed: {summary['report_count']} | "
            f"Summed parse+scrub time: {summary['total_duration_ms']:.1f} ms | "
            f"Total wall time: {summary['total_wall_ms']:.1f} ms"
        ),
        (
            f"Overall peak RSS (worker + OCR child): {overall_peak:.2f} MB "
            f"({summary['vps_ram_utilization_pct']:.2f}% of {summary['vps_total_ram_mb']:.0f} MB "
            f"VPS RAM; {summary['vps_headroom_mb']:.2f} MB headroom)"
        ),
        f"Budget check (--max-peak-mb={max_peak_mb:.1f} MB): {status_label}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark parsing, local CPU OCR, and EN/SW PII scrubbing latency and peak RSS "
            "across all 7 synthetic lab reports."
        )
    )
    parser.add_argument(
        "--synthetic-dir",
        type=Path,
        default=None,
        help="Path to fixtures/synthetic directory (auto-detected by default).",
    )
    parser.add_argument(
        "--mode",
        choices=("isolated", "sequential"),
        default="isolated",
        help="Measure each report in an isolated subprocess (default) or sequentially in-process.",
    )
    parser.add_argument(
        "--max-peak-mb",
        type=float,
        default=DEFAULT_MAX_PEAK_MB,
        help="Fail with exit code 1 if overall peak RSS exceeds this MB threshold.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print benchmark summary as JSON instead of a formatted table.",
    )
    parser.add_argument(
        "--single-file",
        type=Path,
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--single-format",
        type=str,
        default=None,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    if not math.isfinite(args.max_peak_mb) or args.max_peak_mb <= 0:
        parser.error("--max-peak-mb must be a finite positive number.")

    if args.single_file is not None:
        if not args.single_format:
            parser.error("--single-format is required with --single-file.")
        single_result = benchmark_single_report(args.single_file, file_format=args.single_format)
        print(json.dumps(asdict(single_result), sort_keys=True))
        return 0

    summary = run_benchmark(synthetic_dir=args.synthetic_dir, mode=args.mode)
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(format_benchmark_table(summary, max_peak_mb=args.max_peak_mb))

    return 0 if float(summary["overall_peak_rss_mb"]) <= args.max_peak_mb else 1


if __name__ == "__main__":
    raise SystemExit(main())
