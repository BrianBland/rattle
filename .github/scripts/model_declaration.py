#!/usr/bin/env python3
"""Fail a PR whose AI disclosure does not name both the harness and the exact model.

"Antigravity", "Claude", "Cursor" or "an LLM" says too little: the same tool
runs many models, and a model name with no version says nothing about which.
A declaration is `Harness (model-with-version)`, for example
`Claude Code (claude-opus-5-5)` or `Antigravity (gemini-4-neon)`.

It judges two things:
  - The PR description: when the "An LLM helped" box is ticked, the Model(s)
    text on that line must hold at least one declaration, anywhere in it; other
    words around it are fine. A harness with a vague model (`Cursor (auto)`) is refused.
    The label may be `Model(s):`, `Models:` or `Model:`, in any case, with or without bold.
  - Each commit of the PR made on or after CUTOFF: every `Assisted-by:` trailer
    is a declaration, and a commit with a `Co-authored-by:` from an AI address
    also carries an `Assisted-by:` declaration. A commit with an AI trailer needs
    the box ticked in the PR.

Usage: model_declaration.py BASE_REV HEAD_REV   (PR body in $PR_BODY)
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Commits before the rule landed keep their trailers; no one rewrites history for it.
CUTOFF = "2026-12-22"
DECL = re.compile(r"^(?P<harness>[A-Za-z][\w .+/-]*?)\s*\((?P<model>[^()]+)\)$")
VAGUE = {"auto", "latest", "default", "unknown", "any", "best", "max", "fast", "thinking", "pro", "mini"}
# Addresses AI tools sign co-authored commits with.
AI_MAIL = re.compile(r"<[^>]*(anthropic\.com|openai\.com|cursor\.(com|sh)|copilot|codeium|windsurf|"
                     r"antigravity|gemini|google-labs|devin|aider|cognition)[^>]*>", re.I)
EXAMPLE = "Claude Code (claude-opus-5-5) or Antigravity (gemini-4-neon)"
TICKED = re.compile(r"^\s*[-*]\s*\[[xX]\]\s*An LLM helped\b(.*)$", re.M | re.I)
LABEL = re.compile(r"^[\s.:,;-]*\**\s*Models?(?:\(s\))?\s*\**\s*:\s*\**", re.I)


def wanted_line(models=()):
    """The line to paste into the PR description, with the models of the commits' Assisted-by trailers when there are any."""
    named = ", ".join(dict.fromkeys(models)) or EXAMPLE.split(" or ")[0]
    return f"- [x] An LLM helped. Model(s): {named} and what it did: code, tests, docs"


def hint(models=()):
    return f"write the line `{wanted_line(models)}`"


def declaration_problem(text):
    """None if text is one `Harness (model-with-version)` declaration, else why not."""
    text = text.strip().rstrip(".;,")
    m = DECL.match(text)
    if not m:
        return f"'{text}' is not `Harness (model)`, e.g. {EXAMPLE}"
    harness, model = m.group("harness").strip(), m.group("model").strip()
    words = set(re.split(r"[\s._-]+", model.lower()))
    if not re.search(r"[a-z]", model, re.I) or not re.search(r"\d", model):
        return f"'{text}': the model '{model}' has no version; name the exact model, e.g. {EXAMPLE}"
    if words <= VAGUE | {""} or re.fullmatch(r"[\d.\s-]+", model):
        return f"'{text}': '{model}' is not a model"
    if harness.lower() == model.lower():
        return f"'{text}': name the harness (the tool) and the model apart, e.g. {EXAMPLE}"
    return None


# Words in front of a parenthesis that are not a harness, and first words of a parenthesis that is not a model.
STOP = set("a an and or but the this that these those it its is was are were be been as at by for from in into of on to with "
           "via using use used plus then than also both each first second third last all any some "
           "file files line lines step steps part parts commit commits issue issues pr prs round phase item "
           "section page version number see per about around after before over under between wrote written reviewed "
           "implemented tested checked ran run helped drafted".split())
NOT_MODEL = (STOP | set("test tests items item chapter table figure no e.g i.e hour hours minute minutes day days time times "
                        "runs word words byte bytes crate crates fix fixes more less utf ascii unicode sha md rfc iso ipv amd arm "
                        "x".split()))
FAMILIES = VAGUE | set("claude opus sonnet haiku fable gpt chatgpt gemini llama mistral deepseek codex grok qwen glm kimi "
                       "ai llm model models".split())
# Words of the names of the tools that people use. A parenthesis after one of them is read as a model.
HARNESSES = set("claude codex cursor copilot opencode antigravity aider windsurf cline gemini devin vibe goose junie kilo roo "
                "qwen grok".split())
# What stands alone between two commas or an `and` and names a tool or a family with no model.
BARE = HARNESSES | FAMILIES | {"claude code", "codex cli", "github copilot", "gemini cli", "antigravity cli", "mistral vibe",
                              "kilo code", "roo code", "qwen code", "an llm", "an ai", "the llm", "the ai"}
NAME = re.compile(r"[A-Za-z][A-Za-z0-9._ /:-]*")
VERSION = re.compile(r"v?\d+(?:\.\d+)*[a-z]?", re.I)


def model_shape(text):
    """True if text is shaped like the name of a model: a family word first (three letters or more, with or without digits
    after them, or `o3`; a `provider/` before it is fine), then a version in a token of its own or in the family word:
    claude-opus-5-6, GPT-6 Luna, gpt-6.2-sol, qwen3-coder-30b, anthropic/claude-sonnet-5-5. `x86-64`, `3 files`,
    `see #12`, `arm64`, `utf-8` and `adapted from a/b#1` are not."""
    text = text.strip()
    if not NAME.fullmatch(text):
        return False
    tokens = [x for x in re.split(r"[\s_/:-]+", text) if x]
    if any(re.match(r"[a-z]*", x.lower()).group() in NOT_MODEL or x.lower() in NOT_MODEL for x in tokens):
        return False
    first = re.fullmatch(r"([A-Za-z]{3,})(\d[\d.]*)?|(o\d+)", tokens[0])
    if not first:
        return False
    return bool(first.group(2) or first.group(3)) or any(VERSION.fullmatch(x) for x in tokens[1:])


def harness_before(text):
    """The tool named right before a parenthesis: up to three words after the last comma, colon or sentence end."""
    tail = re.split(r"[,;:()]|[.!?]\s|\s[-\u2013\u2014]\s", text)[-1]
    words = []
    for w in reversed(tail.split()):
        w = w.strip("*_`\"'")
        ok = re.fullmatch(r"[A-Za-z][\w.+/-]*", w) and w.lower() not in STOP
        if not ok or (words and not w[0].isupper()) or len(words) == 3:
            break
        words.append(w)
        if not w[0].isupper():
            break
    return " ".join(reversed(words))


def read_field(field):
    """(declarations, problems) found anywhere in the field of a ticked box. A declaration is `Harness (model)` with a
    model of the shape model_shape accepts, or several, separated by commas; other words around it, and parentheses that
    are not about a model such as `(see #12)`, `(3 files)` or `(x86-64)`, are left alone. A harness in front of a
    parenthesis that holds only a family or a vague word (`Claude Code (opus)`, `Cursor (auto)`) is a problem."""
    found, bad = [], []
    for part in re.split(r",|;|\band\b|\s\+\s|\.(?:\s|$)", re.sub(r"\([^()]*\)", "()", field)):
        if re.sub(r"[\s*_`]+", " ", part).strip().lower() in BARE:
            bad.append(f"'{part.strip()}' names a tool and no model: write `Harness (model)`, e.g. {EXAMPLE}")
    for m in re.finditer(r"\(([^()]*)\)", field):
        harness = harness_before(field[:m.start()])
        parts = [x.strip() for x in re.split(r"[,;]", m.group(1)) if x.strip()]
        if not harness or not parts or (harness.lower(), m.group(1).strip().lower()) == ("harness", "model"):
            continue  # `Harness (model)` is the template's own placeholder
        models = [x for x in parts if model_shape(x)]
        for model in models:
            decl = f"{harness} ({model})"
            if harness.lower() == model.lower():
                bad.append(f"'{decl}': name the harness (the tool) and the model apart, e.g. {EXAMPLE}")
            else:
                found.append(decl)
        if not models and attempt(harness, parts):
            bad.append(f"'{harness} ({m.group(1).strip()})': the model has no version; name the exact model, e.g. {EXAMPLE}")
    return found, bad


def attempt(harness, parts):
    """True if a parenthesis after the harness is a model that was tried and is vague: for a tool of HARNESSES any plain word
    (`Cursor (composer)`, `opencode (auto)`), for another tool with a capital only a family or a vague word (`Foo (opus)`)."""
    plain = all(re.fullmatch(r"[A-Za-z][A-Za-z._-]*", x) and x.lower() not in NOT_MODEL for x in parts)
    known = any(w.lower().strip("._-") in HARNESSES for w in harness.split())
    words = [w for x in parts for w in re.split(r"[\s._-]+", x.lower())]
    return plain and (known or (harness[0].isupper() and all(w in FAMILIES for w in words)))


def body_problems(body, models=()):
    body = re.sub(r"<!--.*?-->", "", body or "", flags=re.S)
    m = TICKED.search(body)
    if not m:
        return None  # The box is not ticked.
    label = LABEL.match(m.group(1))
    if not label:
        return [f"the PR ticks 'An LLM helped' but has no `Model(s):` field: {hint(models)}"]
    field = m.group(1)[label.end():].strip()
    found, bad = read_field(field)
    if bad:
        return [f"PR description: {p}" for p in bad] + [hint(models)]
    if not found:
        why = "names no model" if not field or re.fullmatch(r"(?:and what it did:?)?\W*", field, re.I) else "has no `Harness (model)`"
        return [f"the PR ticks 'An LLM helped' but {why} in the field: {hint(models)}"]
    return []


def trailers(message, key):
    return [v.strip() for v in re.findall(rf"^{key}:\s*(.+)$", message, flags=re.M | re.I)]


def commit_problems(sha, date, message):
    out = []
    assisted = trailers(message, "Assisted-by")
    for value in assisted:
        if (p := declaration_problem(value)):
            out.append(f"commit {sha[:10]} Assisted-by: {p}")
    ai = [v for v in trailers(message, "Co-authored-by") if AI_MAIL.search(v)]
    if ai and not assisted:
        out.append(f"commit {sha[:10]} is co-authored by {ai[0]} but has no `Assisted-by: Harness (model)` "
                   f"trailer, e.g. Assisted-by: {EXAMPLE.split(' or ')[0]}")
    return out, bool(assisted or ai)


def commits(base, head, cwd=ROOT):
    log = subprocess.run(["git", "log", "--no-merges", "--format=%H%x00%cs%x00%B%x01", f"{base}..{head}"],
                         cwd=cwd, check=True, capture_output=True, text=True).stdout
    for record in log.split("\x01"):
        if record.strip():
            sha, date, message = record.strip("\n").split("\x00", 2)
            yield sha, date, message


def problems(body, log):
    out, used_ai, models = [], False, []
    for sha, date, message in log:
        if date < CUTOFF:
            continue
        found, ai = commit_problems(sha, date, message)
        out += found
        used_ai |= ai
        models += [v.strip().rstrip(".;,") for v in trailers(message, "Assisted-by") if not declaration_problem(v)]
    declared = body_problems(body, models)
    if declared is None and used_ai:
        out.append(f"commits carry an AI trailer, but the PR does not tick 'An LLM helped' with Harness (model): {hint(models)}")
    return out + (declared or [])


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    bad = problems(os.environ.get("PR_BODY", ""), commits(argv[0], argv[1]))
    for msg in bad:
        print(f"::error::{msg}")
    if not bad:
        print("model-declaration: every AI disclosure names the harness and the exact model")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
