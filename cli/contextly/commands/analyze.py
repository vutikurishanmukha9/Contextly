import json
from pathlib import Path
from rich.table import Table
import typer

from ..utils.console import console
from ..scanners.base import ScannerError
from ..utils.exceptions import ContextlyError
from ..utils.fs import find_project_root
from ..utils.validation import require_directory_exists, require_contextly_initialized
from ..core.analyzer.engine import AnalyzerEngine
from ..utils.exceptions import ValidationError

def analyze_cmd(
    target: str = typer.Argument(".", help="Directory to analyze"),
    model: str = typer.Option("chatgpt", "--model", "-m", help="Target LLM format ('chatgpt' or 'claude')"),
    no_default_excludes: bool = typer.Option(False, "--no-default-excludes", help="Do not exclude default skip lists (like node_modules, dist, etc.)"),
    output_format: str = typer.Option("text", "--format", help="Output format ('text' or 'json')"),
    summary: bool = typer.Option(False, "--summary", "-s", help="Display entry points, core hubs, and domain topology"),
    stats: bool = typer.Option(False, "--stats", "--health", help="Display enterprise repository health score and maintainability metrics"),
    inspect: bool = typer.Option(False, "--inspect", "--deep", help="Inspect repository file sizes"),
    top: int = typer.Option(5, "--top", min=1, help="Number of hotspots or hubs to show")
):
    """Analyze a repository and print intelligence summary or deep architecture metrics"""
    if output_format not in {"text", "json"}:
        raise typer.BadParameter("Use text or json.", param_hint="--format")
    if sum((summary, stats, inspect)) > 1:
        raise typer.BadParameter("Choose one of --summary, --stats, or --inspect.")
    root_dir = find_project_root(Path.cwd())
    
    try:
        require_contextly_initialized(root_dir)
        target_path = Path(target).resolve(strict=False)
        try:
            target_path.relative_to(root_dir)
        except (ValueError, RuntimeError, OSError):
            raise ValidationError("Target directory must be inside the project root directory.")
        if not target_path.exists() or not target_path.is_dir():
            raise ValidationError(f"Target is not a valid directory: {target}")
    except ValidationError as e:
        if output_format == "json":
            typer.echo(json.dumps({"error": str(e)}, indent=2))
        else:
            console.print(f"\n[bold red]Error:[/bold red] {e}")
        raise typer.Exit(1)

    if summary:
        from .summary import summarize
        return summarize(
            root_dir, target_path, as_json=(output_format == "json"), top=top,
            no_default_excludes=no_default_excludes,
        )

    if stats:
        from .stats import report_stats
        return report_stats(
            root_dir, target_path, as_json=(output_format == "json"), top=top,
            no_default_excludes=no_default_excludes,
        )

    if inspect:
        from .inspect import inspect_cmd
        return inspect_cmd(no_default_excludes=no_default_excludes, output_format=output_format, target=target_path, top=top)
        
    try:
        engine = AnalyzerEngine(
            root_dir,
            target_dir=target_path,
            no_default_excludes=no_default_excludes,
        )
        
        if output_format == "text":
            console.print("[dim]Building architecture graph for deep analysis...[/dim]")
        intelligence = engine.analyze(model)
        
    except ScannerError as e:
        if output_format != "json":
            console.print(f"\n[bold red]Scanner Error:[/bold red] {e}")
        else:
            print(json.dumps({"error": f"Scanner Error: {str(e)}"}, indent=2))
        raise typer.Exit(1)
    except ContextlyError as e:
        if output_format != "json":
            console.print(f"\n[bold red]Context-Ly Error:[/bold red] {e}")
        else:
            print(json.dumps({"error": f"Context-Ly Error: {str(e)}"}, indent=2))
        raise typer.Exit(1)
    except Exception as e:
        if output_format != "json":
            console.print(f"\n[bold red]Unexpected Error:[/bold red] {e}")
        else:
            print(json.dumps({"error": f"Unexpected Error: {str(e)}"}, indent=2))
        raise typer.Exit(1)
        
    if output_format != "json":
        console.print("\n[bold green][OK][/bold green] Repository scan complete!\n")
        
        table = Table(title="Repository Intelligence", show_header=False, box=None)
        table.add_column("Category", style="cyan", justify="right")
        table.add_column("Value", style="magenta")
        
        table.add_row("Primary Language", f"[bold]{intelligence.language.primary}[/bold]")
        table.add_row("Frontend Framework", ", ".join(intelligence.frameworks.frontend) if intelligence.frameworks.frontend else "None detected")
        table.add_row("Backend/Tooling", ", ".join(intelligence.frameworks.backend) if intelligence.frameworks.backend else "None detected")
        
        npm_count = len(intelligence.dependencies.npm)
        py_count = len(intelligence.dependencies.python)
        
        if npm_count > 0:
            table.add_row("NPM Dependencies", str(npm_count))
        if py_count > 0:
            table.add_row("Python Dependencies", str(py_count))
            
        console.print(table)
        console.print()
        console.print(f"[dim]Generated advanced PROJECT_CONTEXT.md ({model.lower()} format) in current directory.[/dim]")
    else:
        typer.echo(json.dumps({
            "language": intelligence.language.primary,
            "frameworks": {
                "frontend": intelligence.frameworks.frontend,
                "backend": intelligence.frameworks.backend
            },
            "dependencies": {
                "npm_count": len(intelligence.dependencies.npm),
                "python_count": len(intelligence.dependencies.python)
            },
            "output_file": f"PROJECT_CONTEXT.md"
        }, indent=2))

