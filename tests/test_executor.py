import asyncio
import sys

from spellsheet.executor import extract_refs, interpolate, quote_arg, run_shell


def run(coro):
    return asyncio.run(coro)


def test_interpolate_raw_and_quoted():
    values = {"A1": "hello world", "B2": 7}
    resolver = lambda addr: values.get(addr, "")  # noqa: E731
    assert interpolate("echo {A1}", resolver) == "echo hello world"
    assert interpolate("n={B2}", resolver) == "n=7"
    quoted = interpolate("echo {A1:q}", resolver)
    if sys.platform == "win32":
        assert quoted == 'echo "hello world"'
    else:
        assert quoted == "echo 'hello world'"


def test_interpolate_lowercase_refs():
    assert interpolate("echo {a1}", lambda a: "X") == "echo X"


def test_quote_arg_embedded_quotes():
    if sys.platform == "win32":
        assert quote_arg('say "hi"') == '"say ""hi"""'
    else:
        assert quote_arg("it's") == '\'it\'"\'"\'s\''


def test_extract_refs():
    assert extract_refs("curl {A1}/{B2:q} {nope}") == {"A1", "B2"}


def test_run_shell_captures_stdout():
    result = run(run_shell('python -c "print(6 * 7)"'))
    assert result.exit_code == 0
    assert result.stdout.strip() == "42"
    assert result.timed_out is False
    assert result.duration > 0


def test_run_shell_captures_stderr_and_exit_code():
    result = run(
        run_shell('python -c "import sys; print(\'boom\', file=sys.stderr); sys.exit(5)"')
    )
    assert result.exit_code == 5
    assert "boom" in result.stderr


def test_run_shell_timeout():
    result = run(run_shell('python -c "import time; time.sleep(10)"', timeout=0.5))
    assert result.timed_out is True
    assert result.duration < 8


def test_python_always_on_path():
    # even if the host has no global python, the interpreter running
    # spellsheet is injected into PATH for shell cells
    result = run(run_shell('python -c "import sys; print(sys.version_info[0])"'))
    assert result.stdout.strip() == "3"
