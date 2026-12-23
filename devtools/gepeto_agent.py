#!/usr/bin/env python3
"""
Drive BSC Gepeto as the code writer for one task of an implementation plan.

Gepeto (https://gepeto.bsc.es) is an OpenAI-compatible Chat Completions API.
This script sends it a task section of a plan plus the current contents of the
files that task names, streams the answer, and writes every `=== FILE: path ===`
block it returns into a staging folder. Nothing in the working tree is touched:
the caller diffs the staging folder and applies what is right.

    export GEPETO_API_KEY=...            # already in ~/.bashrc
    python devtools/gepeto_agent.py \
        --plan docs/superpowers/plans/2026-12-23-tcoarse-update.md \
        --task 1 \
        --file Immunoinformatics/Include/tcoarse_steps.py \
        --file Immunoinformatics/Include/Blocks/TCoaRse/QualityMetrics.py \
        --out .gepeto/task1

Needs the BSC network. stdlib only: it runs under any python3.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API_URL = "https://gepeto.bsc.es/api/chat/completions"
DEFAULT_MODEL = "glm5.3-fp8"

FILE_HEADER = re.compile(r"^===\s*FILE:\s*(?P<path>[^=]+?)\s*===\s*$")

SYSTEM_PROMPT = """\
You are a senior Python engineer working inside an existing repository. You are \
given one task of an implementation plan, the current contents of the file to \
rewrite, and context files to rewrite it against.

OUTPUT FORMAT, absolutely strict:
- The FIRST characters of your reply are `=== FILE: ` followed by the path of \
the file to rewrite. No preamble, no plan, no "let me", no explanation, no \
markdown fences. Begin writing the file immediately.
- After that line, emit the COMPLETE new contents of that one file, to its last \
line. No diffs, no ellipses, no "unchanged" placeholders, no commentary.
- Close with a line reading exactly `=== END ===` and write NOTHING after it. \
Not a note, not a caveat, not a question. If something about the task is \
ambiguous, resolve it in the code and say nothing.

ENGINEERING RULES:
- Rewrite only the file you are asked to rewrite. The context files are \
read-only.
- Keep the existing style: module docstrings, comments that explain why, type \
hints as already used, and the existing import order.
- Preserve every public name the task does not explicitly rename.
- Do not reformat code you are not changing.
- If the task is a pure refactor, the behaviour must be byte-identical: the \
command strings the code builds must not change at all.
"""

RETRY_SUFFIX = """\

Your previous reply contained no file. Reply again with NOTHING but the file: \
start at `=== FILE: {target} ===` and write its complete contents. No reasoning.
"""


def read_task(plan_path: str, task_number: int) -> str:
    """Return the section of the plan for `### Task <n>:`, up to the next task."""
    with open(plan_path, encoding="utf-8") as handle:
        lines = handle.readlines()

    start = None
    for index, line in enumerate(lines):
        if line.startswith(f"### Task {task_number}:"):
            start = index
            break

    if start is None:
        raise SystemExit(f"Task {task_number} not found in {plan_path}")

    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("### Task "):
            end = index
            break

    return "".join(lines[start:end])


def read_constraints(plan_path: str) -> str:
    """Return the plan's header and Global Constraints, which apply to every task."""
    with open(plan_path, encoding="utf-8") as handle:
        text = handle.read()

    end = text.find("## Review Focus")

    return text[:end] if end != -1 else text[:4000]


def build_messages(constraints: str, task: str, files: dict, target: str, notes: list) -> list:
    parts = [
        "# Plan header and global constraints\n\n" + constraints,
        "# The task to implement\n\n" + task,
        f"# The file to rewrite: {target}\n",
        f"=== FILE: {target} ===\n{files[target]}",
    ]

    context = {path: text for path, text in files.items() if path != target}

    if context:
        parts.append("# Context files, read-only\n")
        for path, content in context.items():
            parts.append(f"=== FILE: {path} ===\n{content}")

    if notes:
        parts.append(
            "# Defects found in your previous answer — fix every one of them\n\n"
            + "\n".join(f"- {note}" for note in notes)
        )

    parts.append(
        f"Rewrite {target} now, implementing the task. Reply with nothing but "
        f"`=== FILE: {target} ===` and the complete file."
    )

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def stream_completion(
    messages: list,
    model: str,
    key: str,
    timeout: int,
    max_tokens: int,
    temperature: float,
) -> str:
    """
    POST the request and return the full answer, printing progress as it arrives.

    `max_tokens` is a guard, not a budget: glm5.3 is a reasoning model and will
    happily spend half an hour talking itself in a circle ("now let me write the
    file", forever) if the task invites a long answer. Capping the reply bounds
    the damage, and a temperature above 0 is what breaks the repetition.
    """
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
    )

    chunks = []
    started = time.time()
    printed = 0

    with urllib.request.urlopen(request, timeout=timeout) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()

            if not line.startswith("data:"):
                continue

            data = line[5:].strip()

            if data == "[DONE]":
                break

            try:
                event = json.loads(data)
            except json.JSONDecodeError:
                continue

            delta = (event.get("choices") or [{}])[0].get("delta") or {}
            piece = delta.get("content") or ""

            if piece:
                chunks.append(piece)
                printed += len(piece)

                # One dot per 2 KB, so a long reasoning pass still shows life
                if printed >= 2048:
                    printed = 0
                    sys.stderr.write(".")
                    sys.stderr.flush()

    sys.stderr.write(
        f"\n{len(''.join(chunks))} characters in {time.time() - started:.0f}s\n"
    )

    return "".join(chunks)


def split_files(answer: str) -> tuple:
    """Split the answer into {path: content} and the trailing notes."""
    files = {}
    notes = []
    current = None
    buffer = []

    for line in answer.splitlines():
        header = FILE_HEADER.match(line)

        if header:
            if current:
                files[current] = "\n".join(buffer).strip("\n") + "\n"

            current = header.group("path").strip()
            buffer = []
            continue

        if line.strip() in ("=== END ===", "=== NOTES ==="):
            if current:
                files[current] = "\n".join(buffer).strip("\n") + "\n"

            current = None
            buffer = notes
            continue

        buffer.append(line)

    if current:
        files[current] = "\n".join(buffer).strip("\n") + "\n"

    # A model that wraps the whole answer in one fence leaves stray ``` lines
    for path, content in files.items():
        lines = [
            line
            for line in content.splitlines()
            if not line.strip().startswith("```")
        ]
        files[path] = "\n".join(lines) + "\n"

    return files, "\n".join(notes).strip()


def trim_to_valid_python(path: str, content: str) -> tuple:
    """
    Cut any trailing chatter off a python file and report what was removed.

    The model sometimes keeps talking after the file ("Wait - the task says...",
    "Here is the final file:"), with or without the end marker. What it wrote
    first is still a complete, valid module, so the longest prefix that compiles
    is the file: trimming from the end finds it. Returns (content, removed).
    """
    if not path.endswith(".py"):
        return content, 0

    lines = content.splitlines()

    for end in range(len(lines), 0, -1):
        candidate = "\n".join(lines[:end]) + "\n"

        try:
            compile(candidate, path, "exec")
        except SyntaxError:
            continue

        return candidate, len(lines) - end

    return content, 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--task", type=int, required=True)
    parser.add_argument(
        "--file",
        action="append",
        default=[],
        help="A file the task names, repeatable. Sent as context, in order.",
    )
    parser.add_argument(
        "--target",
        required=True,
        help="The one file to rewrite; every other --file is read-only context.",
    )
    parser.add_argument(
        "--note",
        action="append",
        default=[],
        help="A correction to apply on top of the task, repeatable. Use it to "
        "send back the defects found in a previous answer.",
    )
    parser.add_argument("--out", required=True, help="Staging folder for the answer")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--max-tokens", type=int, default=16000)
    parser.add_argument("--temperature", type=float, default=0.35)
    arguments = parser.parse_args()

    key = os.environ.get("GEPETO_API_KEY")

    if not key:
        raise SystemExit("GEPETO_API_KEY is not set")

    files = {}
    for path in list(arguments.file) + [arguments.target]:
        if path in files:
            continue
        with open(path, encoding="utf-8") as handle:
            files[path] = handle.read()

    messages = build_messages(
        read_constraints(arguments.plan),
        read_task(arguments.plan, arguments.task),
        files,
        arguments.target,
        arguments.note,
    )

    sent = sum(len(message["content"]) for message in messages)
    print(
        f"Task {arguments.task}: rewriting {arguments.target} with "
        f"{len(files) - 1} context files, {sent} characters to {arguments.model}",
        file=sys.stderr,
    )

    answer = stream_completion(
        messages,
        arguments.model,
        key,
        arguments.timeout,
        arguments.max_tokens,
        arguments.temperature,
    )

    if "=== FILE:" not in answer:
        print("No file in the answer; retrying once, tersely", file=sys.stderr)
        messages.append({"role": "assistant", "content": answer[-2000:]})
        messages.append(
            {"role": "user", "content": RETRY_SUFFIX.format(target=arguments.target)}
        )
        answer = stream_completion(
            messages,
            arguments.model,
            key,
            arguments.timeout,
            arguments.max_tokens,
            arguments.temperature,
        )

    os.makedirs(arguments.out, exist_ok=True)

    with open(os.path.join(arguments.out, "answer.md"), "w", encoding="utf-8") as raw:
        raw.write(answer)

    written, notes = split_files(answer)

    if not written:
        print("No file blocks in the answer; see answer.md", file=sys.stderr)
        return 1

    for path, content in written.items():
        destination = os.path.join(arguments.out, path)
        os.makedirs(os.path.dirname(destination), exist_ok=True)

        content, removed = trim_to_valid_python(path, content)

        with open(destination, "w", encoding="utf-8") as handle:
            handle.write(content)

        trailer = f", {removed} trailing lines trimmed" if removed else ""
        print(f"wrote {destination} ({len(content.splitlines())} lines{trailer})")

    if notes:
        with open(
            os.path.join(arguments.out, "NOTES.txt"), "w", encoding="utf-8"
        ) as handle:
            handle.write(notes + "\n")
        print("\n" + notes)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
