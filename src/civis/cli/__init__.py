"""
CIVIS command-line entry point.

Wired with Typer. Subcommands live in sibling modules (session.py for
fase A, adversarial.py for fase C, certify.py for onda-1 F2.3); others
will land in later phases. This file assembles the app and exports
`main` so `python -m civis` and `python -m civis.cli` find it.
"""

import typer

from civis.cli.adversarial import adversarial_app
from civis.cli.certify import certify_command
from civis.cli.session import session_command

# no_args_is_help=True prints help when the user runs `python -m civis` with
# nothing. add_completion=False keeps the surface small; shell completion is
# a wk-6 concern.
app = typer.Typer(
    help="CIVIS — Virtual Citizen Simulator for public-service agent training.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def _root_callback() -> None:
    """
    Root callback exists solely to force Typer to render `civis` as a
    subcommand app rather than promoting the single command to root.
    Without this, Typer would flatten `civis session` into just `civis`.
    """


app.command("session", help="Run one training session with an agent + persona.")(
    session_command
)
app.add_typer(
    adversarial_app,
    name="adversarial",
    help="Run adversarial batteries and JudgeDeceiver-pointwise attacks.",
)
app.command(
    "certify",
    help="Issue a proficiency certificate PDF based on recorded sessions.",
)(certify_command)


@app.command("voice", help="Start the full-duplex voice gateway (http://127.0.0.1:8602).")
def voice_command(
    host: str = typer.Option("127.0.0.1", help="Interface to bind; keep it local."),
    port: int = typer.Option(8602, help="Port the Streamlit app expects (CIVIS_VOICE_URL)."),
) -> None:
    """Serve the voice gateway; Ctrl+C stops it."""
    from civis.voice.gateway import run

    run(host=host, port=port)


def main() -> None:
    """Entry point used by `python -m civis`."""
    app()


if __name__ == "__main__":
    main()
