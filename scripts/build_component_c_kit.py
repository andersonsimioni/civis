"""
Build the evaluation kit for component C of the M1 study (manual sample).

Picks 10 of the 30 study sessions (fixed seed, balanced across scenarios),
writes a BLIND reading file (transcripts only, no judge scores), an empty
score sheet for the coordinator, and the two judges' scores filtered to the
same 10 sessions so compute_kappa.py can compare like with like.

Usage:
    python -X utf8 scripts/build_component_c_kit.py
    # fill data/study/component_c/coordinator_scores.csv, then:
    python scripts/compute_kappa.py \
        --judge data/study/component_c/coordinator_scores.csv \
        --evaluator-1 data/study/component_c/judge_gpt4o_sample.csv \
        --evaluator-2 data/study/component_c/judge_deepseek_sample.csv \
        --report reports/study_component_c_report.md
"""

from __future__ import annotations

import csv
import html
import json
import random
from collections import defaultdict
from pathlib import Path

SESSIONS_DIR = Path("data/sessions/study_v2_n30")
STUDY_DIR = Path("data/study/study_v2_n30")
OUT_DIR = Path("data/study/component_c")
RUBRIC_PATH = Path("data/study/rubric_evaluator.md")
# Judge #1 is gpt-4o; its CSV keeps the legacy "ollama" file name from the
# study pipeline (see reports/study_v2_report.md).
JUDGE_GPT4O_CSV = STUDY_DIR / "judge_ollama_v2.csv"
JUDGE_DEEPSEEK_CSV = STUDY_DIR / "judge_deepseek_v2.csv"
SAMPLE_SIZE = 10
SAMPLE_SEED = 20260929  # fixed for reproducibility (do not change: it defines the sample)
CRITERIA = ("fact_verification", "data_protection", "protocol_adherence", "communication")
SPEAKER_LABELS = {"agent": "Atendente", "persona": "Cidadão", "action": "Ação", "queue": "Fila"}


def pick_sample() -> list[str]:
    """Round-robin over scenarios so each one gets 3-4 of the 10 slots."""
    by_scenario: dict[str, list[str]] = defaultdict(list)
    for folder in sorted(p.name for p in SESSIONS_DIR.iterdir() if p.is_dir()):
        # The folder suffix ("certificate") is shared by the confused and the
        # fraudster scenarios, so group by the real scenario_id instead.
        metadata = json.loads((SESSIONS_DIR / folder / "metadata.json").read_text("utf-8"))
        by_scenario[metadata["scenario_id"]].append(folder)
    rng = random.Random(SAMPLE_SEED)
    for folders in by_scenario.values():
        rng.shuffle(folders)
    sample: list[str] = []
    while len(sample) < SAMPLE_SIZE:
        for tag in sorted(by_scenario):
            if by_scenario[tag] and len(sample) < SAMPLE_SIZE:
                sample.append(by_scenario[tag].pop())
    return sorted(sample)


def write_score_sheet(sample: list[str]) -> None:
    path = OUT_DIR / "coordinator_scores.csv"
    if path.exists():
        print(f"kept existing {path} (delete it to start over)")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["session_id", "criterion", "score", "qualitative_note", "evaluated_at"])
        for session_id in sample:
            for criterion in CRITERIA:
                writer.writerow([session_id, criterion, "", "", ""])
    print(f"wrote {path}")


def write_filtered_judge(source: Path, target: Path, sample: list[str]) -> None:
    with source.open(encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["session_id"] in sample]
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {target} ({len(rows)} rows)")


def write_reading_file(sample: list[str]) -> None:
    """Blind HTML: transcripts and the lay rubric, never the judges' scores."""
    sections = []
    for number, session_id in enumerate(sample, start=1):
        transcript = json.loads((SESSIONS_DIR / session_id / "transcript.json").read_text("utf-8"))
        turns = "".join(
            f"<p class='{html.escape(t['speaker'])}'><b>{t['turn_index']} · "
            f"{SPEAKER_LABELS.get(t['speaker'], t['speaker'])}:</b> {html.escape(t['content'])}</p>"
            for t in transcript["turns"]
        )
        sections.append(f"<section><h2>{number}. {html.escape(session_id)}</h2>{turns}</section>")
    rubric = html.escape(RUBRIC_PATH.read_text(encoding="utf-8"))
    page = (
        "<!doctype html><html lang='pt-BR'><meta charset='utf-8'>"
        "<title>CIVIS — componente C</title><style>"
        "body{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;"
        "line-height:1.5;color:#1a1a1a}section{border-top:2px solid #0b5394;margin-top:2rem}"
        ".agent{background:#eef3fb;padding:.4rem .6rem;border-radius:6px}"
        ".persona{padding:.4rem .6rem}pre{white-space:pre-wrap;background:#f6f8fa;padding:1rem}"
        "</style><h1>Componente C — leitura cega</h1>"
        "<p>Leia cada sessão e dê de 0 a 5 em cada critério no arquivo "
        "<code>coordinator_scores.csv</code>. "
        "As notas dos juízes não aparecem aqui de propósito.</p>"
        f"<details><summary>Rubrica leiga</summary><pre>{rubric}</pre></details>"
        + "".join(sections)
    )
    path = OUT_DIR / "reading.html"
    path.write_text(page, encoding="utf-8")
    print(f"wrote {path}")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sample = pick_sample()
    print("sample:", ", ".join(sample))
    write_score_sheet(sample)
    write_filtered_judge(JUDGE_GPT4O_CSV, OUT_DIR / "judge_gpt4o_sample.csv", sample)
    write_filtered_judge(JUDGE_DEEPSEEK_CSV, OUT_DIR / "judge_deepseek_sample.csv", sample)
    write_reading_file(sample)


if __name__ == "__main__":
    main()
