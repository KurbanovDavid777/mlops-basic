"""Stage 2: profile a longer training run: where the time and the memory go."""

import cProfile
import io
import json
import pstats
import resource
import sys
import time
from collections.abc import Callable
from pathlib import Path

import psutil
import yaml

from mlops_hw6.experiment import Setup, build
from mlops_hw6.train import train

PARAMS = Path("params.yaml")
SUMMARY = Path("metrics/profile.json")
REPORT = Path("profile/report.md")
TOP_FUNCTIONS = 12


def rss_mb() -> float:
    """Current resident set size of the process, MB."""
    return psutil.Process().memory_info().rss / 2**20


def peak_rss_mb() -> float:
    """Peak resident set size of the process, MB (``ru_maxrss`` is in KB on Linux)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 2**20 if sys.platform == "darwin" else peak / 2**10


def fit_like_train(
    setup: Setup,
    settings: dict,
    epochs: int,
    on_epoch: Callable[[int, float], None] | None = None,
) -> None:
    """Train for ``epochs`` epochs with the learning rate of the settings."""
    train(
        setup.model,
        setup.train_loader,
        epochs=epochs,
        lr=settings["lr"],
        on_epoch=on_epoch,
    )


def top_functions(profiler: cProfile.Profile) -> str:
    """Return the functions with the largest internal time as a text table."""
    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.strip_dirs().sort_stats("tottime").print_stats(TOP_FUNCTIONS)
    lines = stream.getvalue().splitlines()
    header = next(
        i for i, line in enumerate(lines) if line.lstrip().startswith("ncalls")
    )
    return "\n".join(lines[header:]).rstrip()


def report(
    settings: dict,
    n_samples: int,
    epochs: int,
    seconds: float,
    memory: list[tuple[str, float]],
    profiler: cProfile.Profile,
) -> str:
    """Put the measurements into a markdown report."""
    peak = peak_rss_mb()
    shape = ", ".join(
        f"`{name}={settings[name]}`"
        for name in ("hidden_dim", "num_blocks", "batch_size")
    )
    lines = [
        "# Profile",
        "",
        f"{shape}: {epochs} epochs on {n_samples} samples.",
        "",
        "## Summary",
        "",
        "| Measure | Value |",
        "| ------- | ----- |",
        f"| Training time | {seconds:.2f} s |",
        f"| Peak memory | {peak:.0f} MB |",
        "",
        "## Time",
        "",
        f"Top {TOP_FUNCTIONS} functions by internal time (`cProfile`):",
        "",
        "```",
        top_functions(profiler),
        "```",
        "",
        "## Memory",
        "",
        "Resident memory after each step:",
        "",
        "| Step | Memory, MB | Change, MB |",
        "| ---- | ----------: | ----------: |",
    ]
    previous = 0.0
    for step, megabytes in memory:
        lines.append(f"| {step} | {megabytes:.0f} | {megabytes - previous:+.0f} |")
        previous = megabytes
    return "\n".join(lines) + "\n"


def main() -> None:
    params = yaml.safe_load(PARAMS.read_text())
    settings, profiling = params["train"], params["profile"]
    epochs, n_samples = profiling["epochs"], profiling["n_samples"]

    # Timed run: wall time and resident memory after every step.
    memory: list[tuple[str, float]] = [("imports", rss_mb())]
    setup = build(settings, n_samples=n_samples)
    memory.append(("dataset and model", rss_mb()))
    started = time.perf_counter()
    fit_like_train(
        setup,
        settings,
        epochs,
        on_epoch=lambda epoch, _: memory.append((f"epoch {epoch + 1}", rss_mb())),
    )
    seconds = time.perf_counter() - started

    # Profiled run: the same training under cProfile shows where the time goes.
    setup = build(settings, n_samples=n_samples)
    profiler = cProfile.Profile()
    profiler.enable()
    fit_like_train(setup, settings, epochs)
    profiler.disable()

    summary = {
        "train_time_s": round(seconds, 3),
        "peak_rss_mb": round(peak_rss_mb(), 1),
    }
    SUMMARY.parent.mkdir(exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=2) + "\n")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(report(settings, n_samples, epochs, seconds, memory, profiler))


if __name__ == "__main__":
    main()
