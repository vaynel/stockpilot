"""Coding agents used as language models: Claude Code, Codex and Gemini CLI, run on this server without an API key.

An agent is signed in on the server's own account with its own subscription. The server runs it once for one prompt,
with its tools off, in an empty directory, and with none of the server's secrets in its environment.
"""
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_SECONDS = 120


class AgentError(Exception):
    """code is one of agent_not_installed, agent_failed, agent_timeout."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Agent:
    name: str
    binary: str
    # (id, name) of the models to choose from. The agent's own account decides which of them it may use.
    models: tuple[tuple[str, str], ...]


AGENTS: dict[str, Agent] = {
    "claude_code": Agent("Claude Code", "claude", (("sonnet", "Claude Sonnet"), ("opus", "Claude Opus"), ("haiku", "Claude Haiku"))),
    "codex": Agent("Codex", "codex", (("default", "Codex의 기본 모델"),)),
    "gemini_cli": Agent("Gemini CLI", "gemini", (("default", "Gemini CLI의 기본 모델"),)),
}


def path_of(key: str) -> str | None:
    """Where the agent's program is. A service started by systemd does not have the installing user's own bin directory in its PATH."""
    home = Path.home()
    extra = [str(home / ".local/bin"), str(home / "bin"), str(home / ".npm-global/bin"), "/usr/local/bin"]
    return shutil.which(AGENTS[key].binary, path=os.pathsep.join([os.environ.get("PATH", ""), *extra]))


def run(args: list[str], prompt: str, cwd: str) -> subprocess.CompletedProcess:
    """Runs the agent. Its environment holds where its login is and nothing of the server's own settings."""
    env = {name: os.environ[name] for name in ("HOME", "PATH", "LANG", "USER") if name in os.environ}
    env.setdefault("HOME", str(Path.home()))
    return subprocess.run(args, input=prompt, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, cwd=cwd, env=env, check=False)


def ask(key: str, model: str | None, system: str, prompt: str) -> dict:
    """One prompt, one answer: {"text", "model", "input_tokens", "output_tokens"}. Tokens are None when the agent does not report them."""
    program = path_of(key)
    if not program:
        raise AgentError("agent_not_installed", AGENTS[key].binary)
    with tempfile.TemporaryDirectory(prefix="stockpilot-agent-") as cwd:
        try:
            return {"claude_code": _claude, "codex": _codex, "gemini_cli": _gemini}[key](program, model, system, prompt, cwd)
        except subprocess.TimeoutExpired:
            raise AgentError("agent_timeout", f"{TIMEOUT_SECONDS}s") from None
        except OSError as error:
            raise AgentError("agent_failed", type(error).__name__) from None


def _claude(program: str, model: str | None, system: str, prompt: str, cwd: str) -> dict:
    # No tools, no project or user settings, no MCP servers, nothing kept on disk: the agent only writes text.
    args = [program, "-p", "--output-format", "json", "--tools", "", "--system-prompt", system, "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config"]
    done = run(args + (["--model", model] if model else []), prompt, cwd)
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        raise AgentError("agent_failed", (done.stderr or done.stdout).strip()[:200]) from None
    if done.returncode or answer.get("is_error") or not isinstance(answer.get("result"), str):
        raise AgentError("agent_failed", str(answer.get("result") or answer.get("subtype") or done.stderr).strip()[:200])
    usage = answer.get("usage") or {}
    taken = usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    return {"text": answer["result"], "model": next(iter(answer.get("modelUsage") or {}), model), "input_tokens": taken or None, "output_tokens": usage.get("output_tokens")}


def _codex(program: str, model: str | None, system: str, prompt: str, cwd: str) -> dict:
    # Codex has no separate system prompt in this mode: the rules go first in the prompt. It may read but not write or run anything.
    last = os.path.join(cwd, "answer.txt")
    args = [program, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral", "--ignore-rules", "--color", "never", "-o", last]
    done = run(args + (["-m", model] if model and model != "default" else []) + ["-"], system + "\n\n" + prompt, cwd)
    text = Path(last).read_text(encoding="utf-8").strip() if os.path.exists(last) else ""
    if done.returncode or not text:
        raise AgentError("agent_failed", (done.stderr or done.stdout).strip()[-200:])
    return {"text": text, "model": None if model == "default" else model, "input_tokens": None, "output_tokens": None}


def _gemini(program: str, model: str | None, system: str, prompt: str, cwd: str) -> dict:
    # Gemini CLI takes the rules and the facts on stdin and the instruction with -p. Plan mode lets it read but change nothing.
    args = [program, "-p", "위의 규칙과 사실대로 답하라.", "-o", "json", "--approval-mode", "plan", "--skip-trust"]
    done = run(args + (["-m", model] if model and model != "default" else []), system + "\n\n" + prompt, cwd)
    try:  # a refusal comes as JSON too, on the error stream
        answer = json.loads(done.stdout.strip() or done.stderr.strip())
    except ValueError:
        raise AgentError("agent_failed", (done.stderr or done.stdout).strip()[:200]) from None
    if done.returncode or answer.get("error") or not isinstance(answer.get("response"), str):
        raise AgentError("agent_failed", str((answer.get("error") or {}).get("message") or done.stderr).strip()[:200])
    return {"text": answer["response"], "model": None if model == "default" else model, "input_tokens": None, "output_tokens": None}


def check(key: str) -> None:
    """Asks the agent for one word. It answers only when it is installed and signed in."""
    ask(key, "haiku" if key == "claude_code" else None, "한 낱말로만 답한다.", "ok 라고만 답하라.")
