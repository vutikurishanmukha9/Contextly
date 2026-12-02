import json
import typer
from pathlib import Path
from rich.table import Table
from rich.panel import Panel

from ..utils.console import console
from ..utils.fs import find_project_root
from ..utils.validation import require_contextly_initialized
from ..utils.exceptions import ValidationError, ContextlyError
from ..core.graph.builder import ImportGraphBuilder
from ..core.graph.validator import GraphValidator
from ..core.graph.insights import summarize_imports
from ..types.models import NodeType

def summary_cmd():
    """Generate a human-readable repository summary"""
    root_dir = find_project_root(Path.cwd())
    return summarize(root_dir, root_dir)


def summarize(
    root_dir: Path,
    target_dir: Path,
    *,
    as_json: bool = False,
    top: int = 10,
    no_default_excludes: bool = False,
):
    try:
        require_contextly_initialized(root_dir)
    except (ValidationError, ContextlyError) as e:
        if as_json:
            typer.echo(json.dumps({"error": str(e)}))
        else:
            console.print(f"[bold red]Error:[/bold red] {e}")
        raise typer.Exit(1)
        
    status_ctx = console.status("[dim]Analyzing repository architecture...[/dim]")
    if not as_json:
        status_ctx.start()
    
    try:
        builder = ImportGraphBuilder(
            root_dir, target_dir=target_dir, no_default_excludes=no_default_excludes, use_cache=True,
        )
        graph = builder.build()
        validator = GraphValidator()
        graph = validator.validate(graph)
    except (ValidationError, ContextlyError) as e:
        if as_json:
            typer.echo(json.dumps({"error": str(e)}))
        else:
            console.print(f"[bold red]Error:[/bold red] {e}")
        raise typer.Exit(1)
        
    finally:
        if not as_json:
            status_ctx.stop()
    
    entry_points, core_hubs = summarize_imports(graph)
    file_nodes = [node for node in graph.nodes if node.type == NodeType.FILE]

    # 3. Identify Domains (Top-level directories in src or root)
    domains = set()
    for node in file_nodes:
        if not node.path: continue
        
        path_obj = Path(node.path)
        if path_obj.is_absolute():
            try:
                rel = path_obj.relative_to(root_dir)
            except ValueError:
                continue
        else:
            rel = path_obj
            
        parts = rel.parts
        if len(parts) > 1:
            # If it's in src or app, the domain is the next level
            if parts[0] in ("src", "app", "lib", "cli", "frontend", "backend"):
                if len(parts) > 2:
                    domains.add(f"{parts[0]}/{parts[1]}")
            else:
                domains.add(parts[0])
            
    # Stats row
    total_files = len(file_nodes)
    total_funcs = len([n for n in graph.nodes if n.type.value == "FUNCTION"])
    total_classes = len([n for n in graph.nodes if n.type.value == "CLASS"])
    if as_json:
        typer.echo(json.dumps({
            "files": total_files,
            "classes": total_classes,
            "functions": total_funcs,
            "domains": sorted(domains),
            "entry_points": [node.path for node in entry_points[:top]],
            "core_hubs": [
                {"file": node.path, "incoming_imports": degree}
                for node, degree in core_hubs[:top]
            ],
        }, indent=2))
        return

    console.print(f"\n[bold green]Repository Summary[/bold green] ({target_dir.name})\n")
    
    stats_table = Table(show_header=False, box=None)
    stats_table.add_row("[bold]Total Files:[/bold]", str(total_files))
    stats_table.add_row("[bold]Total Classes:[/bold]", str(total_classes))
    stats_table.add_row("[bold]Total Functions:[/bold]", str(total_funcs))
    console.print(Panel(stats_table, title="[cyan]Scale[/cyan]", border_style="cyan", expand=False))
    
    # Domains
    console.print("\n[bold]Primary Domains / Modules:[/bold]")
    for d in sorted(list(domains))[:15]:
        console.print(f"  - [cyan]{d}[/cyan]")
    if len(domains) > 15:
        console.print(f"  - ... and {len(domains) - 15} more")
        
    # Entry Points
    console.print("\n[bold]Likely Entry Points (Executable / Routes):[/bold]")
    for e in entry_points[:top]:
        try:
            rel = Path(e.path).relative_to(root_dir)
        except ValueError:
            rel = e.path
        console.print(f"  - {rel}")
        
    # Core Hubs
    console.print("\n[bold]Core Hubs (Most Depended-Upon Files):[/bold]")
    for h, deg in core_hubs[:top]:
        try:
            rel = Path(h.path).relative_to(root_dir)
        except ValueError:
            rel = h.path
        console.print(f"  - {rel} [dim]({deg} incoming imports)[/dim]")
    
    console.print("\n[dim]Hint: Run `contextly impact <file>` on a core hub to see its blast radius.[/dim]\n")
