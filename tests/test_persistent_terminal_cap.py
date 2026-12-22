import asyncio

from tools.core.persistent_terminal import PersistentTerminal, TerminalSession


def test_conpty_output_retained_at_500_lines():
    session = TerminalSession(name="t", command="echo", cwd=__import__("pathlib").Path("."), shell_type="bash")
    terminal = PersistentTerminal(session)
    # Feed 600 single-line chunks.
    for i in range(600):
        terminal.session.output.append(f"line {i}\n")
    terminal._trim_output_to_lines(500)
    # Total retained lines must not exceed 500.
    total = sum(c.count("\n") for c in terminal.session.output)
    assert total <= 500
    assert terminal.session.output[-1].strip() == "line 599"


def test_conpty_output_single_oversized_chunk_trimmed():
    session = TerminalSession(name="t", command="echo", cwd=__import__("pathlib").Path("."), shell_type="bash")
    terminal = PersistentTerminal(session)
    terminal.session.output.append("".join(f"line {i}\n" for i in range(600)))
    terminal._trim_output_to_lines(500)
    total = sum(c.count("\n") for c in terminal.session.output)
    assert total <= 500
    assert "line 599" in terminal.session.output[-1]