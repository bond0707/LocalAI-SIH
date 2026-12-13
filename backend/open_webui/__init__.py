from typing import Annotated

import typer

app = typer.Typer()


def version_callback(value: bool) -> None:
    if value:
        from open_webui.env import VERSION

        # LICENSE covers this Open WebUI CLI identifier.
        # Do not alter, remove, obscure, or replace it except as LICENSE permits:
        # https://docs.openwebui.com/license.
        typer.echo(f'Open WebUI version: {VERSION}')
        raise typer.Exit()


@app.command()
def main(
    version: Annotated[bool | None, typer.Option('--version', callback=version_callback)] = None,
):
    pass


@app.command()
def serve(host: str | None = None, port: int | None = None):
    from open_webui.serve_local import launch
    launch(host, port)


@app.command()
def dev(port: int = 8080):
    from open_webui.serve_local import launch
    launch('127.0.0.1', port)


if __name__ == '__main__':
    app()
