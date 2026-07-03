from __future__ import annotations
from rich.console import Console
from rich.theme import Theme

_theme = Theme({
    "info": "cyan",
    "success": "green bold",
    "warn": "yellow",
    "error": "red bold",
    "source": "magenta",
})

console = Console(theme=_theme)


def info(msg: str) -> None:
    console.print(f"[info]ℹ[/]  {msg}")


def success(msg: str) -> None:
    console.print(f"[success]✓[/]  {msg}")


def warn(msg: str) -> None:
    console.print(f"[warn]⚠[/]  {msg}")


def error(msg: str) -> None:
    console.print(f"[error]✗[/]  {msg}")


def source(name: str, count: int) -> None:
    console.print(f"[source]{name}[/] → {count} jobs")
