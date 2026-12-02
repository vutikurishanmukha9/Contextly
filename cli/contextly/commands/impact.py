import json
import typer
from pathlib import Path
from rich.table import Table
from rich.panel import Panel

from ..utils.console import clipboard_allowed, console
from ..utils.fs import find_project_root
from ..utils.validation import require_contextly_initialized
from ..core.graph.builder import ImportGraphBuilder
from ..core.graph.validator import GraphValidator
from ..core.impact.engine import ImpactEngine
from ..core.explainer.engine import ExplainerEngine
from ..utils.io import save_command_result
import pyperclip

def impact_cmd(
    target: str = typer.Argument(..., help="Target file or entity to analyze blast radius for, or domain name to explain"),
    explain: bool = typer.Option(False, "--explain", "-e", help="Generate an offline domain context payload for an AI tool"),
    visual: bool = typer.Option(False, "--visual", "-v", help="Display visual cascade tree diagram of affected dependents"),
    no_clipboard: bool = typer.Option(False, "--no-clipboard", help="Skip copying context to clipboard in explain mode"),
    output_format: str = typer.Option("text", "--format", help="Output format ('text' or 'json')"),

):
    """Analyze the blast radius of modifying a target file, or explain domain architecture"""
    if output_format not in {"text", "json"}:
        raise typer.BadParameter("Use text or json.", param_hint="--format")
    if explain and output_format == "json":
        raise typer.BadParameter("JSON output is available for dependency impact.", param_hint="--format")
    as_json = output_format == "json"

    def fail(error):
        if as_json:
            typer.echo(json.dumps({"error": str(error)}), err=True)
        else:
            console.print(f"[bold red]Error:[/bold red] {error}")
        raise typer.Exit(1)

    root_dir = find_project_root(Path.cwd())
    
    try:
        require_contextly_initialized(root_dir)
    except Exception as error:
        fail(error)

    if explain:
        engine = ExplainerEngine(root_dir=root_dir)
        try:
            prompt = engine.explain(target)
            out_file = save_command_result("explain", [target], prompt, root_dir)
            console.print(f"[bold green][OK][/bold green] [bold]Context payload saved to: {out_file}[/bold]")
            if clipboard_allowed(no_clipboard):
                try:
                    pyperclip.copy(prompt)
                    console.print("[yellow]Notice: Proprietary source architecture has also been copied to your OS clipboard. Clear it when finished if on a shared/synced device.[/yellow]")
                except Exception as e:
                    console.print(f"[yellow]Warning: Could not copy to clipboard. ({e})[/yellow]")
            return
        except Exception as e:
            console.print(f"[bold red]Error explaining domain '{target}':[/bold red] {e}")
            raise typer.Exit(1)
        
    status_ctx = console.status("[dim]Building graph and calculating blast radius...[/dim]")
    if not as_json:
        status_ctx.start()

    try:
        builder = ImportGraphBuilder(root_dir, use_cache=True)
        graph = builder.build()
        validator = GraphValidator()
        graph = validator.validate(graph)
        
        engine = ImpactEngine(graph)
        path_input, separator, symbol = target.partition("::")
        target_path = Path(path_input)
        if target_path.is_absolute() or (Path.cwd() / target_path).is_file():
            path_input = target_path.resolve().relative_to(root_dir).as_posix()
        target = path_input + (separator + symbol if separator else "")
        impact = engine.analyze_impact(target)
    except Exception as error:
        fail(error)
    finally:
        if not as_json:
            status_ctx.stop()

    if as_json:
        findings = {}
        for risk, groups in impact.items():
            findings[risk] = {
                kind: [
                    {
                        **node.model_dump(mode="json"),
                        "chain": [
                            {
                                **edge.model_dump(mode="json"),
                                "from_path": engine.node_lookup[edge.source_id].path,
                                "to_path": engine.node_lookup[edge.target_id].path,
                            }
                            for edge in engine.dependency_chain(node.id)
                        ],
                    }
                    for node in nodes
                ]
                for kind, nodes in groups.items()
            }
        typer.echo(json.dumps({"target": target, "truncated": engine.truncated, "impact": findings}, indent=2))
        return

    console.print(f"\n[bold]Blast Radius[/bold]\n")
    
    if visual:
        tree = engine.generate_visual_tree(target, impact)
        console.print(Panel(tree, title="[bold]Blast Radius Dependency Cascade[/bold]", border_style="cyan"))
        console.print()
    
    total_files = sum(len(impact[risk]["files"]) for risk in impact)
    entities = [node for groups in impact.values() for node in groups["entities"]]
    if total_files == 0 and not entities:
        console.print("[dim]No blast radius detected (no dependents found).[/dim]\n")
        raise typer.Exit(0)
    if entities:
        console.print(f"[bold]Symbols Affected:[/bold] {len(entities)}")
        for entity in entities[:10]:
            chain = engine.dependency_chain(entity.id)
            location = chain[0].location if chain else None
            source = f"{location.path}:{location.start_line}" if location else entity.path
            console.print(f"- {source} :: {entity.name}", markup=False)
        
    overall_risk = "LOW"
    for r in ["HIGH", "MEDIUM", "LOW"]:
        if impact[r]["files"] or impact[r]["entities"]:
            overall_risk = r
            break
            
    domains = set()
    for risk in impact:
        for f in impact[risk]["files"]:
            try:
                file_path = Path(f.path)
                rel = file_path.relative_to(root_dir).as_posix() if file_path.is_absolute() else file_path.as_posix()
                parts = rel.split('/')
                if len(parts) > 1:
                    if parts[0] in ('src', 'lib', 'app', 'packages') and len(parts) > 2:
                        domains.add(parts[1])
                    else:
                        domains.add(parts[0])
            except ValueError:
                pass
                
    critical = impact["HIGH"]["files"]
    if not critical:
        critical = impact["MEDIUM"]["files"]
        
    console.print(f"[bold]Files Affected:[/bold] {total_files}\n")
    
    if domains:
        console.print(f"[bold]Domains:[/bold]")
        for d in sorted(domains)[:10]:
            console.print(f"- {d}")
        if len(domains) > 10:
            console.print(f"- ... and {len(domains) - 10} more")
        console.print("")
        
    color = {"HIGH": "red", "MEDIUM": "yellow", "LOW": "green"}[overall_risk]
    console.print(f"[bold]Risk:[/bold]\n[{color}]{overall_risk}[/{color}]\n")
    
    if critical:
        console.print(f"[bold]Most Critical Dependents:[/bold]")
        for f in critical[:10]:
            try:
                file_path = Path(f.path)
                rel = file_path.relative_to(root_dir).as_posix() if file_path.is_absolute() else file_path.as_posix()
            except ValueError:
                rel = f.name
            console.print(f"- {rel}")
        if len(critical) > 10:
            console.print(f"- ... and {len(critical) - 10} more")
        console.print("")
