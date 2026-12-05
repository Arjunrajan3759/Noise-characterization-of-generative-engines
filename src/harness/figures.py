"""Original static figures with scope, provenance, both-axis CIs and demo watermark."""

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.figure import Figure

from harness.config import ExperimentConfig, config_hash

COLORS = ["#236B67", "#B85C38", "#6554A4", "#9C6F19", "#3066A0", "#9E4770"]
SCOPE = "Closed fictional corpus; these models and this setup only."


def validate_models(frame: pd.DataFrame) -> bool:
    kinds = set(frame["model_id"].str.startswith("synthetic/"))
    if len(kinds) != 1:
        raise ValueError("figures refuse to mix synthetic and real models")
    return True in kinds


def bounds(row: Any, key: str) -> tuple[float, float]:
    value, low, high = float(row[key]), float(row[key + "_low"]), float(row[key + "_high"])
    if not np.isfinite([value, low, high]).all():
        raise ValueError(f"missing finite {key} confidence interval")
    return low, high


def finish(
    fig: Figure, name: str, cfg: ExperimentConfig, meta: dict[str, Any], synthetic: bool
) -> Path:
    fig.text(0.5, 0.035, SCOPE, ha="center", fontsize=8)
    fig.text(
        0.5,
        0.012,
        f"spec {meta['spec_version']} | SHA-256 {meta['data_hash']}",
        ha="center",
        fontsize=6,
    )
    if synthetic:
        fig.text(
            0.5,
            0.52,
            "SYNTHETIC DATA",
            ha="center",
            va="center",
            fontsize=30,
            color="#6A4550",
            alpha=0.22,
            rotation=20,
        )
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    target = cfg.paths.figures / name
    fig.savefig(
        target,
        dpi=140,
        metadata={
            "spec_version": meta["spec_version"],
            "data_hash": meta["data_hash"],
            "watermark": "SYNTHETIC DATA" if synthetic else "",
        },
    )
    plt.close(fig)
    return target


def scatter(frame: pd.DataFrame, x: str, y: str, title: str) -> tuple[Figure, Any]:
    fig, ax = plt.subplots(figsize=(10, 6))
    ax.set_facecolor("#F5F4EF")
    for index, (_, row) in enumerate(frame.iterrows()):
        color = COLORS[index % len(COLORS)]
        marker = "o" if row["arm"] == "local" else "s"
        label = row["model_id"] + (" (calibration)" if row["calibration"] else "")
        xlow, xhigh = bounds(row, x)
        ylow, yhigh = bounds(row, y)
        ax.hlines(row[y], xlow, xhigh, color=color)
        ax.vlines(row[x], ylow, yhigh, color=color)
        ax.plot(
            row[x],
            row[y],
            marker=marker,
            color=color,
            markerfacecolor="none" if row["calibration"] else color,
            markersize=8,
            label=label,
        )
    ax.set(xlabel=x, ylabel=y, title=title)
    ax.grid(alpha=0.18)
    if not frame.empty:
        ax.legend(fontsize=8)
    return fig, ax


def generate_figures(cfg: ExperimentConfig) -> list[Path]:
    summary = pd.read_csv(cfg.paths.exports / "model_summary.csv", encoding="utf-8")
    meta = json.loads((cfg.paths.exports / "meta.json").read_text(encoding="utf-8"))
    if meta["config_hash"] != config_hash(cfg):
        raise ValueError("exports belong to a different config")
    synthetic = validate_models(summary)
    if meta["spec_version"] != cfg.spec_version:
        raise ValueError("export spec version mismatch")
    cfg.paths.figures.mkdir(parents=True, exist_ok=True)
    primary = summary[(summary.condition == "primary") & ~summary.incomplete].copy()
    if primary.empty:
        raise ValueError("no complete model-query data eligible for plotting")
    if (primary.G <= 0).any():
        raise ValueError("log-axis generated tokens must be positive")
    paths = []
    fig, ax = scatter(primary, "G", "C", "Citation consistency and generated tokens")
    ax.set_xscale("log")
    ax.set(xlabel="Generated tokens per run (log scale)", ylabel="Consistency (%)", ylim=(0, 105))
    minimum = min(primary.G_low.min(), cfg.figures.G_max) * 0.7
    ax.fill_between(
        [max(0.01, minimum), cfg.figures.G_max],
        cfg.figures.C_min,
        100,
        color="#236B67",
        alpha=0.08,
        label="Accuracy-gated region",
    )
    eligible = primary[(primary.A >= cfg.figures.A_min) & ~primary.calibration]
    # Gate and calibration are encoded in annotations as well as Pareto eligibility.
    for _, row in primary.iterrows():
        if row.A < cfg.figures.A_min:
            ax.annotate(
                "below accuracy gate",
                (row.G, row.C),
                xytext=(5, -14),
                textcoords="offset points",
                fontsize=7,
            )
    if len(eligible) >= cfg.figures.pareto_min_points:
        frontier = []
        best = -1.0
        for _, row in eligible.sort_values(["G", "C"], ascending=[True, False]).iterrows():
            if row.C > best:
                frontier.append((row.G, row.C))
                best = row.C
        ax.plot([p[0] for p in frontier], [p[1] for p in frontier], color="#444444", linewidth=1)
    paths.append(finish(fig, "fig1.png", cfg, meta, synthetic))
    fig, ax = scatter(primary, "C", "A", "Answer accuracy and citation consistency")
    ax.set(xlabel="Consistency (%)", ylabel="Fact accuracy", ylim=(-0.05, 1.05))
    paths.append(finish(fig, "fig2.png", cfg, meta, synthetic))
    floor = summary[(summary.condition == "floor") & ~summary.incomplete]
    fig, ax = scatter(floor, "floor_cited", "floor_answer", "Noise floor by model")
    ax.set(
        xlabel="Share differing from modal cited set",
        ylabel="Share differing from modal answer",
        xlim=(-0.05, 1.05),
        ylim=(-0.05, 1.05),
    )
    paths.append(finish(fig, "fig3.png", cfg, meta, synthetic))
    fig, ax = plt.subplots(figsize=(10, 6))
    for index, (_, row) in enumerate(primary.iterrows()):
        positions = np.arange(3) + index * 0.08
        scores = [row[f"C_{cls}"] for cls in ("U", "D", "C")]
        color = COLORS[index % len(COLORS)]
        for position, cls in zip(positions, ("U", "D", "C"), strict=True):
            low, high = bounds(row, f"C_{cls}")
            ax.vlines(position, low, high, color=color)
        ax.plot(
            positions,
            scores,
            linestyle="none",
            marker="o" if row.arm == "local" else "s",
            color=color,
            markerfacecolor="none" if row.calibration else color,
            label=row.model_id + (" (calibration)" if row.calibration else ""),
        )
    ax.set(
        xticks=[0, 1, 2],
        xticklabels=["U", "D", "C"],
        ylabel="Consistency (%)",
        xlabel="Query class (categorical)",
        title="Consistency by query class",
        ylim=(0, 105),
    )
    ax.legend(fontsize=8)
    paths.append(finish(fig, "fig4.png", cfg, meta, synthetic))
    return paths
