import json
import shlex
from pathlib import Path
import typer
from rich.table import Table

from ..utils.console import clipboard_allowed, console
from ..utils.validation import require_contextly_initialized
from ..utils.exceptions import ValidationError, ContextlyError
from ..core.packer.engine import PackerEngine
from ..core.packer.focused import build_focused_pack
from ..utils.paths import resolve_source_file, safe_resolve
from ..utils.payload import fuse_context

from ..utils.config import load_config_model
from ..utils.fs import find_project_root
from typing import List, Optional

def pack_cmd(
    target: Optional[str] = typer.Argument(None, help="Directory to pack (e.g., 'src/auth' or '.')"),
    name: str = typer.Option(None, "--name", "-n", help="Name of the context pack (defaults to directory name)"),
    profile: str = typer.Option(None, "--profile", "-p", help="Use a profile defined in .contextly/config.yaml"),
    max_tokens: int = typer.Option(None, "--max-tokens", help="Drop least relevant files to fit within this limit"),
    raw: bool = typer.Option(False, "--raw", help="Output raw file contents instead of extracting structural knowledge"),
    no_default_excludes: bool = typer.Option(False, "--no-default-excludes", help="Do not exclude default skip lists (like node_modules, dist, etc.)"),
    output_format: str = typer.Option("text", "--format", help="Output format ('text' or 'json')"),
    task: str = typer.Option(None, "--task", "-t", help="Focus context around a specific task (e.g. 'add authentication')"),
    force: bool = typer.Option(False, "--force", "-f", help="Force pack generation even if estimated size exceeds 100,000 tokens"),
    standalone: bool = typer.Option(False, "--standalone", help="Do not fuse with PROJECT_CONTEXT.md architecture layer"),
    no_clipboard: bool = typer.Option(False, "--no-clipboard", help="Skip copying output to clipboard"),
    env: bool = typer.Option(False, "--env", help="Print a POSIX shell variable assignment"),
    stdout: bool = typer.Option(False, "--stdout", help="Print the complete prompt for use in scripts or redirection"),
    diff_base: Optional[str] = typer.Option(None, "--diff-base", help="Start with working-tree changes against a local Git commit or ref"),
    max_prompt_tokens: Optional[int] = typer.Option(None, "--max-prompt-tokens", min=1, help="Budget the full focused prompt, including conventions and framing"),
    strict_prompt_budget: bool = typer.Option(False, "--strict-prompt-budget", help="Require exact cl100k_base counts from a local tokenizer cache"),
    explain_selection: bool = typer.Option(False, "--explain-selection", help="Build a focused pack and show its selection manifest path"),
):
    """Bundle a directory into an LLM-ready Context Pack markdown file"""
    if output_format not in {"text", "json"}:
        raise typer.BadParameter("Use text or json.", param_hint="--format")
    if sum((env, stdout, output_format == "json")) > 1:
        raise typer.BadParameter("Choose one of --env, --stdout, or --format json.")

    root_dir = find_project_root(Path.cwd())
    show_summary = output_format == "text" and not (env or stdout)
    focused = diff_base is not None or max_prompt_tokens is not None or strict_prompt_budget or explain_selection

    def fail(error: Exception) -> None:
        if output_format == "json":
            typer.echo(json.dumps({"error": str(error)}), err=True)
        elif env or stdout:
            typer.echo(f"Error: {error}", err=True)
        else:
            console.print(f"[bold red]Error:[/bold red] {error}")
        raise typer.Exit(1)
    

    if not target and not profile:
        target = "."

    target_paths: List[Path] = []
    pack_name = name

    try:
        require_contextly_initialized(root_dir)
        
        if profile:
            config = load_config_model(root_dir)
            if profile not in config.profiles:
                raise ValidationError(f"Profile '{profile}' not found in .contextly/config.yaml")
                
            for p in config.profiles[profile]:
                path = root_dir / p
                try:
                    resolved_path = path.resolve(strict=False)
                    resolved_path.relative_to(root_dir)
                except (ValueError, RuntimeError, OSError):
                    raise ValidationError(f"Profile path '{p}' must be inside the project root directory.")
                
                if not resolved_path.exists():
                    if show_summary:
                        console.print(f"[yellow]Warning:[/yellow] Profile path '{p}' does not exist. Skipping.")
                    continue
                
                target_paths.append(resolved_path)
            
            if not target_paths:
                raise ValidationError(f"No valid paths found for profile '{profile}'.")
                
            if not pack_name:
                pack_name = f"profile_{profile}"
                
        else:
            target_path = Path(target).resolve(strict=False)
            try:
                target_path.relative_to(root_dir)
            except (ValueError, RuntimeError, OSError):
                raise ValidationError("Target directory must be inside the project root directory.")
                
            if not target_path.exists():
                raise ValidationError(f"Target directory does not exist: {target}")
            if not target_path.is_dir():
                raise ValidationError(f"Target is not a directory: {target}")
                
            target_paths.append(target_path)
                
            if not pack_name:
                pack_name = target_path.name
                
        if pack_name == "" or pack_name == ".":
            pack_name = root_dir.name
                    
    except (ContextlyError, OSError, RuntimeError) as error:
        fail(error)

    target_str = f"profile '{profile}'" if profile else f"'{target}'"
    status = (
        console.status(f"[bold blue]Packing {target_str} into '{pack_name}'...", spinner="point")
        if show_summary else None
    )
    if status is not None:
        status.start()
    prepared = None
    try:
        engine = PackerEngine(root_dir, no_default_excludes=no_default_excludes)
        if focused:
            prepared = build_focused_pack(
                engine, target_paths, pack_name, task=task or "", diff_base=diff_base,
                max_prompt_tokens=max_prompt_tokens or 16000, max_pack_tokens=max_tokens,
                strict=strict_prompt_budget, standalone=standalone, raw=raw,
            )
            token_estimate, file_count, output_file = prepared.token_count, prepared.file_count, prepared.output
            token_type = "Exact Prompt Tokens (cl100k_base)" if prepared.exact else "Estimated Prompt Tokens"
            skipped_files, excluded_count = [], prepared.budget_excluded
        else:
            token_estimate, token_type, file_count, output_file, skipped_files, excluded_count = engine.pack(
                target_paths, pack_name, max_tokens, raw, task, force
            )
    except Exception as error:
        fail(error)
    finally:
        if status is not None:
            status.stop()

    if show_summary:
        console.print(f"\n[bold green][OK][/bold green] Context Pack '{pack_name}' created!\n")

        if skipped_files:
            for path in skipped_files:
                console.print(f"[yellow]Warning:[/yellow] Could not read {path.relative_to(root_dir)}")
            console.print()
        
        table = Table(title="Pack Summary", show_header=False, box=None)
        table.add_column("Metric", style="cyan", justify="right")
        table.add_column("Value", style="magenta")
        
        table.add_row("Source", target_str)
        table.add_row("Files Packed", str(file_count))
        table.add_row(token_type, f"{token_estimate:,}")
        table.add_row("Output Location", str(output_file.relative_to(root_dir)))
        if prepared is not None:
            table.add_row("Selection Manifest", str(prepared.manifest.relative_to(root_dir)))
            table.add_row("Excerpts Included", str(prepared.excerpt_count))
            if excluded_count:
                table.add_row("Excerpts Excluded (Token Limit)", str(excluded_count))
        
        if prepared is None and max_tokens and excluded_count > 0:
            table.add_row("Files Excluded (Token Limit)", str(excluded_count), style="red")
            
        console.print(table)
        
        if prepared is None and max_tokens and excluded_count > 0:
            console.print(f"\n[bold yellow]Note:[/bold yellow] {excluded_count} files were automatically excluded to fit within the {max_tokens} token limit.")
        elif token_estimate > 100000:
            console.print("\n[bold red]Warning:[/bold red] This pack is massive (>100k tokens). Make sure your LLM supports large context windows!")
    elif output_format == "json":
        report = {
            "source": target_str,
            "pack_name": pack_name,
            "files_packed": file_count,
            "token_estimate": token_estimate,
            "token_type": token_type,
            "output_location": str(output_file.relative_to(root_dir)),
            "excluded_count": excluded_count,
            "skipped_count": len(skipped_files)
        }
        if prepared is not None:
            report.update({
                "prompt_tokens": prepared.token_count,
                "exact_prompt_tokens": prepared.exact,
                "excerpt_count": prepared.excerpt_count,
                "skipped_count": prepared.skipped_count,
                "selection_manifest": prepared.manifest.relative_to(root_dir).as_posix(),
            })
        typer.echo(json.dumps(report, indent=2))
        
    if not (env or stdout or clipboard_allowed(no_clipboard) and show_summary):
        return
    if prepared is not None and explain_selection and (env or stdout):
        typer.echo(f"Selection manifest: {prepared.manifest.relative_to(root_dir)}", err=True)

    try:
        payload = prepared.prompt if prepared is not None else output_file.read_text(encoding="utf-8")
        is_fused = False
        if not standalone and prepared is None:
            intel_path = safe_resolve(root_dir / "PROJECT_CONTEXT.md", root_dir)
            if intel_path.is_file():
                intel_path = resolve_source_file(intel_path, root_dir)
                intelligence = intel_path.read_text(encoding="utf-8")
                payload = fuse_context(intelligence, payload, pack_name)
                is_fused = True
    except (ContextlyError, OSError, UnicodeError) as error:
        if env or stdout:
            fail(error)
        console.print(f"[yellow]Warning:[/yellow] Could not prepare clipboard payload: {error}")
        return

    if stdout:
        typer.echo(payload, nl=False)
        return

    if env:
        if "\x00" in payload:
            fail(ContextlyError("The pack contains a NUL character and cannot be exported to a shell variable."))
        typer.echo(f"export CONTEXTLY_PACK={shlex.quote(payload)}")
        return

    if is_fused:
        console.print("[bold green][OK][/bold green] Intelligence Fused with [cyan]PROJECT_CONTEXT.md[/cyan]")

    try:
        import pyperclip
        pyperclip.copy(payload)
    except pyperclip.PyperclipException:
        console.print("[yellow]Clipboard unavailable. The context pack was saved.[/yellow]")
    else:
        if is_fused:
            console.print("[green]Prompt copied to clipboard! Ready to paste into ChatGPT or Claude.[/green]")
        else:
            console.print("[green]Context Pack copied to clipboard![/green]")
    console.print()
