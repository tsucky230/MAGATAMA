"""MAGATAMA CLI - Command Line Interface.

This module provides the main CLI for the MAGATAMA MCP server.
"""

import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from magatama_mcp import __version__
from magatama_mcp.server import MagatamaMcpServer

console = Console()


@click.group()
@click.version_option(version=__version__, prog_name="MAGATAMA")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """MAGATAMA - AI Coding Support via Model Context Protocol.

    MAGATAMA (勾玉) provides knowledge graph context to AI coding assistants
    via the Model Context Protocol (MCP).
    """
    ctx.ensure_object(dict)
    ctx.obj["server"] = MagatamaMcpServer()


@cli.command()
@click.argument("path", type=click.Path(exists=True))
@click.option(
    "--pattern",
    "-p",
    multiple=True,
    default=["**/*.py"],
    help="Glob pattern for files to include",
)
@click.option(
    "--exclude",
    "-e",
    multiple=True,
    default=[],
    help="Glob pattern for files to exclude",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(),
    default=None,
    help="Path to save the knowledge graph (JSON)",
)
@click.pass_context
def parse(
    ctx: click.Context,
    path: str,
    pattern: tuple[str, ...],
    exclude: tuple[str, ...],
    output: str | None,
) -> None:
    """Parse source files and build knowledge graph.

    PATH can be a file or directory.
    """
    import asyncio

    server: MagatamaMcpServer = ctx.obj["server"]
    path_obj = Path(path)

    if path_obj.is_file():
        console.print(f"[blue]Parsing file:[/blue] {path}")
        result = asyncio.run(server.call_tool("parse_file", {"file_path": path}))

        if result["success"]:
            console.print(f"[green]✓[/green] Parsed {result['entities_count']} entities")
        else:
            console.print(f"[red]✗[/red] Errors: {result['errors']}")
            raise SystemExit(1)
    else:
        console.print(f"[blue]Parsing directory:[/blue] {path}")
        result = asyncio.run(
            server.call_tool(
                "parse_directory",
                {
                    "directory": path,
                    "patterns": list(pattern),
                    "exclude_patterns": list(exclude),
                },
            )
        )

        if result["success"]:
            console.print(
                f"[green]✓[/green] Parsed {result['files_processed']} files, "
                f"{result['total_entities']} entities"
            )
        else:
            console.print(f"[red]✗[/red] Errors: {result['errors']}")
            raise SystemExit(1)

    # Persist the freshly built graph if an output path was requested.
    if output:
        output_path = Path(output).resolve()
        save_result = asyncio.run(server.call_tool("save_graph", {"file_path": str(output_path)}))
        if save_result.get("success", True):
            console.print(f"[green]✓[/green] Saved knowledge graph to: {output_path}")
        else:
            console.print(f"[red]✗[/red] Failed to save graph: {save_result.get('error')}")
            raise SystemExit(1)


@cli.command()
@click.argument("path", type=click.Path(exists=True, file_okay=False))
@click.option(
    "--exclude",
    "-e",
    multiple=True,
    help="Glob pattern (relative to PATH) for files/directories to skip",
)
@click.option(
    "--package",
    "-p",
    "packages",
    multiple=True,
    help="Import name to look for in string literals (safety net); repeatable",
)
@click.option("--json", "as_json", is_flag=True, help="Print the full result as JSON")
@click.option("--internal", is_flag=True, help="Include imports between modules inside PATH")
@click.option("--args", "args", is_flag=True, help="Include the shape of call arguments")
def usage(
    path: str,
    exclude: tuple[str, ...],
    packages: tuple[str, ...],
    as_json: bool,
    internal: bool,
    args: bool,
) -> None:
    """Map which external packages the code under PATH uses.

    Exit code 0 even if there are gaps (places that could not be analyzed);
    2 if PATH is not a directory; 1 on an unexpected error.
    """
    import json

    from magatama_core.application.usecases.external_usage_usecase import (
        ExternalUsageUseCase,
        RootNotFoundError,
    )

    try:
        result = ExternalUsageUseCase().execute(
            path,
            exclude=list(exclude),
            packages=list(packages),
            include_internal=internal,
            include_args=args,
        )
        # 標準出力は完成した結果だけにするため、出力の文字列も先に作る
        data = result.to_dict()
        text = json.dumps(data, ensure_ascii=False)
    except RootNotFoundError as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(2) from exc
    except Exception as exc:
        click.echo(f"Error: {type(exc).__name__}: {exc}", err=True)
        raise SystemExit(1) from exc

    if as_json:
        click.echo(text)
        return

    console.print(data["root"], style="bold", markup=False, highlight=False)
    scanned = ", ".join(f"{lang}: {count}" for lang, count in data["files_scanned"].items())
    console.print(f"Files scanned: {scanned}")
    console.print(
        f"Imports: {len(data['imports'])}  Uses: {len(data['uses'])}  Gaps: {len(data['gaps'])}"
    )
    for item in data["imports"]:
        console.print(
            f"  {item['top']}  ({item['module']}, {item['context']})  "
            f"{item['file']}:{item['line']}",
            markup=False,
            highlight=False,
        )
    for gap in data["gaps"]:
        where = f"{gap['file']}:{gap['line']}" if gap["line"] else gap["file"]
        console.print(f"  gap {gap['kind']}  {where}", markup=False, highlight=False)


@cli.command()
@click.argument("path", type=click.Path(exists=True))
@click.option("--file", "file", required=True, help="File path relative to the comP workspace")
@click.option("--function", "function", required=True, help="Function name, or Scope.name")
@click.option("--line", type=int, default=None, help="Definition line of the function")
@click.option("--depth", type=int, default=3, show_default=True, help="Levels to trace (1-10)")
@click.option("--json", "as_json", is_flag=True, help="Print the full result as JSON")
def callers(
    path: str,
    file: str,
    function: str,
    line: int | None,
    depth: int,
    as_json: bool,
) -> None:
    """Trace the callers of a function using the comP index under PATH.

    Exit code 0 whatever the status; 2 if FILE or FUNCTION is empty; 1 on an
    unexpected error. no_indexed_callers does not prove the function is never called.
    """
    import json

    from magatama_core.application.usecases.trace_callers_usecase import TraceCallersUseCase

    try:
        data = TraceCallersUseCase().execute(path, file, function, line=line, depth=depth).to_dict()
        text = json.dumps(data, ensure_ascii=False)
    except ValueError as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(2) from exc
    except Exception as exc:
        click.echo(f"Error: {type(exc).__name__}: {exc}", err=True)
        raise SystemExit(1) from exc

    if as_json:
        click.echo(text)
        return

    status = data["status"] + (f" ({data['reason']})" if data["reason"] else "")
    console.print(f"status: {status}", markup=False, highlight=False)
    start = data["start"]
    if start:
        scope = f"{start['scope']}." if start["scope"] else ""
        console.print(
            f"start: {scope}{start['name']}  {start['file']}:{start['line']}",
            markup=False,
            highlight=False,
        )
    for message in data["errors"]:
        console.print(f"  {message}", markup=False, highlight=False)
    for node in data["nodes"]:
        scope = f"{node['scope']}." if node["scope"] else ""
        stale = "  (stale)" if node["stale"] else ""
        console.print(
            f"  depth {node['depth']}  {scope}{node['name']} ({node['kind']})  "
            f"{node['file']}:{node['line']}{stale}",
            markup=False,
            highlight=False,
        )
    if data["truncated"]:
        console.print("  (more callers beyond --depth)", markup=False, highlight=False)


@cli.command()
@click.option(
    "--transport",
    "-t",
    type=click.Choice(["stdio", "sse"]),
    default="stdio",
    help="Transport type (default: stdio)",
)
@click.option(
    "--port",
    "-p",
    type=int,
    default=8080,
    help="Port for SSE transport (default: 8080)",
)
def serve(transport: str, port: int) -> None:
    """Start the MCP server.

    The server can run in two modes:
    - stdio: Standard input/output (for direct integration)
    - sse: Server-Sent Events over HTTP (for web clients)
    """
    from magatama_mcp.server.protocol import create_mcp_server

    if transport == "sse":
        console.print("[blue]Starting MAGATAMA MCP Server (SSE)[/blue]")
        console.print(f"  Port: {port}")
        mcp = create_mcp_server()
        mcp.run(transport="sse", port=port)
    else:
        # stdio mode - run silently for MCP clients
        mcp = create_mcp_server()
        mcp.run(transport="stdio")


@cli.command()
def info() -> None:
    """Show MAGATAMA server information."""
    import asyncio

    from magatama_mcp.server.protocol import create_mcp_server

    table = Table(title="MAGATAMA Server Information")
    table.add_column("Property", style="cyan")
    table.add_column("Value", style="green")

    table.add_row("Name", "MAGATAMA (勾玉)")
    table.add_row("Version", __version__)
    table.add_row("Protocol", "MCP (Model Context Protocol)")

    # Use the actual MCP server to get tool/resource counts
    mcp = create_mcp_server()
    tools = asyncio.run(mcp.list_tools())
    resources = asyncio.run(mcp.list_resources())

    table.add_row("Tools", str(len(tools)))
    table.add_row("Resources", str(len(resources)))

    console.print(table)

    # Show tools
    console.print("\n[bold]Available Tools:[/bold]")
    for tool in tools:
        console.print(f"  • [cyan]{tool.name}[/cyan]: {tool.description}")

    # Show resources
    console.print("\n[bold]Available Resources:[/bold]")
    for resource in resources:
        console.print(f"  • [cyan]{resource.uri}[/cyan]: {resource.description}")


@cli.command()
@click.argument("output", type=click.Path())
@click.pass_context
def save(ctx: click.Context, output: str) -> None:
    """Save the knowledge graph to a file.

    OUTPUT is the path to save the JSON file.
    """
    import asyncio

    server: MagatamaMcpServer = ctx.obj["server"]
    output_path = Path(output)

    console.print(f"[blue]Saving knowledge graph to:[/blue] {output}")
    result = asyncio.run(server.call_tool("save_graph", {"file_path": str(output_path)}))

    if result["success"]:
        console.print(
            f"[green]✓[/green] Saved {result['entities_count']} entities, {result['relationships_count']} relationships"
        )
    else:
        console.print(f"[red]✗[/red] Error: {result.get('error', 'Unknown error')}")
        raise SystemExit(1)


@cli.command()
@click.argument("input_file", type=click.Path(exists=True))
@click.pass_context
def load(ctx: click.Context, input_file: str) -> None:
    """Load a knowledge graph from a file.

    INPUT_FILE is the path to the JSON file to load.
    """
    import asyncio

    server: MagatamaMcpServer = ctx.obj["server"]
    input_path = Path(input_file)

    console.print(f"[blue]Loading knowledge graph from:[/blue] {input_file}")
    result = asyncio.run(server.call_tool("load_graph", {"file_path": str(input_path)}))

    if result["success"]:
        console.print(
            f"[green]✓[/green] Loaded {result['entities_count']} entities, {result['relationships_count']} relationships"
        )
    else:
        console.print(f"[red]✗[/red] Error: {result.get('error', 'Unknown error')}")
        raise SystemExit(1)


@cli.command()
@click.argument("query_text")
@click.option(
    "--type",
    "-t",
    "entity_type",
    type=click.Choice(
        [
            "module",
            "class",
            "function",
            "method",
            "variable",
            "constant",
            "parameter",
            "interface",
            "type_alias",
            "enum",
            "property",
            "decorator",
            "import",
        ]
    ),
    default=None,
    help="Filter by entity type",
)
@click.option(
    "--max-results",
    "-n",
    type=int,
    default=20,
    help="Maximum number of results (default: 20)",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    help="Output in JSON format",
)
@click.option(
    "--graph",
    "-g",
    type=click.Path(exists=True),
    default=None,
    help="Path to knowledge graph file to load",
)
@click.pass_context
def query(
    ctx: click.Context,
    query_text: str,
    entity_type: str | None,
    max_results: int,
    output_json: bool,
    graph: str | None,
) -> None:
    """Search entities in the knowledge graph.

    QUERY_TEXT is the search query (matches entity names).

    Examples:

        magatama query "parse" --type function

        magatama query "User" --max-results 5 --json

        magatama query "config" --graph ./my_graph.json
    """
    import asyncio
    import json as json_module

    server: MagatamaMcpServer = ctx.obj["server"]

    # Load graph if specified
    if graph:
        result = asyncio.run(server.call_tool("load_graph", {"file_path": graph}))
        if not result["success"]:
            console.print(f"[red]✗[/red] Failed to load graph: {result.get('error')}")
            raise SystemExit(1)

    # Build search arguments
    search_args: dict = {
        "query": query_text,
        "limit": max_results,
    }
    if entity_type:
        search_args["entity_type"] = entity_type

    # Execute search
    result = asyncio.run(server.call_tool("search_entities", search_args))

    entities = result.get("entities", [])

    if output_json:
        # JSON output
        console.print(json_module.dumps(entities, indent=2, ensure_ascii=False))
    else:
        # Human-readable output
        if not entities:
            console.print(f"[yellow]No entities found matching '{query_text}'[/yellow]")
            return

        console.print(f"[bold]Found {len(entities)} entities:[/bold]\n")

        for entity in entities:
            type_color = {
                "module": "blue",
                "class": "green",
                "function": "yellow",
                "method": "cyan",
                "variable": "magenta",
            }.get(entity.get("type", ""), "white")

            console.print(
                f"  [{type_color}]{entity.get('type', 'unknown')}[/{type_color}] "
                f"[bold]{entity.get('name', 'N/A')}[/bold]"
            )
            if entity.get("location"):
                loc = entity["location"]
                console.print(f"    📁 {loc.get('file', 'N/A')}:{loc.get('line', '?')}")
            if entity.get("docstring"):
                doc = (
                    entity["docstring"][:80] + "..."
                    if len(entity.get("docstring", "")) > 80
                    else entity.get("docstring", "")
                )
                console.print(f"    📝 {doc}")
            console.print()


@cli.command()
@click.option(
    "--graph",
    "-g",
    type=click.Path(exists=True),
    default=None,
    help="Path to knowledge graph file to load",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    help="Output in JSON format",
)
@click.pass_context
def stats(
    ctx: click.Context,
    graph: str | None,
    output_json: bool,
) -> None:
    """Show knowledge graph statistics.

    Displays information about registered entities and relationships.

    Examples:

        magatama stats

        magatama stats --graph ./my_graph.json

        magatama stats --json
    """
    import asyncio
    import json as json_module

    server: MagatamaMcpServer = ctx.obj["server"]

    # Load graph if specified
    if graph:
        result = asyncio.run(server.call_tool("load_graph", {"file_path": graph}))
        if not result["success"]:
            console.print(f"[red]✗[/red] Failed to load graph: {result.get('error')}")
            raise SystemExit(1)

    # Read stats resource
    stats_data = asyncio.run(asyncio.to_thread(server.read_resource_sync, "magatama://graph/stats"))

    if output_json:
        console.print(json_module.dumps(stats_data, indent=2, ensure_ascii=False))
    else:
        table = Table(title="Knowledge Graph Statistics")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green", justify="right")

        table.add_row("Total Entities", str(stats_data.get("entity_count", 0)))
        table.add_row("Total Relationships", str(stats_data.get("relationship_count", 0)))

        # Entity types breakdown
        entity_types = stats_data.get("entities_by_type", {})
        if entity_types:
            console.print(table)
            console.print()

            type_table = Table(title="Entities by Type")
            type_table.add_column("Type", style="cyan")
            type_table.add_column("Count", style="green", justify="right")

            for etype, count in sorted(entity_types.items(), key=lambda x: -x[1]):
                type_table.add_row(etype, str(count))

            console.print(type_table)
        else:
            console.print(table)


@cli.command()
@click.option(
    "--graph",
    "-g",
    type=click.Path(exists=True),
    default=None,
    help="Path to knowledge graph file to load",
)
@click.option(
    "--repair",
    "-r",
    is_flag=True,
    help="Automatically repair found issues",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    help="Output in JSON format",
)
@click.pass_context
def validate(
    ctx: click.Context,
    graph: str | None,
    repair: bool,
    output_json: bool,
) -> None:
    """Validate knowledge graph integrity.

    Checks for orphaned entities, invalid references, and duplicates.
    Use --repair to automatically fix found issues.

    Examples:

        magatama validate --graph ./my_graph.json

        magatama validate --graph ./my_graph.json --repair

        magatama validate --json
    """
    import asyncio
    import json as json_module

    from magatama_core.application.services import GraphValidator

    server: MagatamaMcpServer = ctx.obj["server"]

    # Load graph if specified
    if graph:
        graph_path = Path(graph).resolve()
        console.print(f"[blue]Loading graph:[/blue] {graph_path}")
        result = asyncio.run(server.call_tool("load_graph", {"file_path": str(graph_path)}))
        if not result.get("success"):
            console.print(
                f"[red]✗[/red] Failed to load graph: {result.get('error', 'unknown error')}"
            )
            raise SystemExit(1)

    # Get the knowledge graph
    kg = server._knowledge_graph

    # Create validator
    validator = GraphValidator(kg)

    # Run validation
    console.print("[blue]Validating graph integrity...[/blue]")
    validation_result = validator.validate()

    if output_json:
        output = {
            "is_valid": validation_result.is_valid,
            "entities_checked": validation_result.entities_checked,
            "relationships_checked": validation_result.relationships_checked,
            "error_count": validation_result.error_count,
            "warning_count": validation_result.warning_count,
            "issues": [
                {
                    "type": issue.issue_type,
                    "severity": issue.severity,
                    "description": issue.description,
                }
                for issue in validation_result.issues
            ],
        }
        console.print(json_module.dumps(output, indent=2, ensure_ascii=False))
    else:
        # Human-readable output
        if validation_result.is_valid:
            console.print("[green]✓[/green] Graph is valid")
        else:
            console.print("[red]✗[/red] Graph has integrity issues")

        console.print(f"  Entities checked: {validation_result.entities_checked}")
        console.print(f"  Relationships checked: {validation_result.relationships_checked}")

        if validation_result.issues:
            console.print()

            # Group issues by severity
            errors = [i for i in validation_result.issues if i.severity == "error"]
            warnings = [i for i in validation_result.issues if i.severity == "warning"]

            if errors:
                console.print(f"[red]Errors ({len(errors)}):[/red]")
                for issue in errors[:10]:  # Show first 10
                    console.print(f"  • {issue.description}")
                if len(errors) > 10:
                    console.print(f"  ... and {len(errors) - 10} more")

            if warnings:
                console.print(f"[yellow]Warnings ({len(warnings)}):[/yellow]")
                for issue in warnings[:10]:  # Show first 10
                    console.print(f"  • {issue.description}")
                if len(warnings) > 10:
                    console.print(f"  ... and {len(warnings) - 10} more")

    # Repair if requested
    if repair and not validation_result.is_valid:
        console.print()
        console.print("[blue]Repairing graph...[/blue]")
        repair_result = validator.repair()

        if repair_result.success:
            console.print("[green]✓[/green] Repair completed")
            if repair_result.invalid_relationships_removed > 0:
                console.print(
                    f"  Removed {repair_result.invalid_relationships_removed} invalid relationships"
                )
            if repair_result.orphaned_nodes_removed > 0:
                console.print(f"  Removed {repair_result.orphaned_nodes_removed} orphaned entities")

            # Save repaired graph if path was specified
            if graph:
                console.print(f"[blue]Saving repaired graph to:[/blue] {graph}")
                save_result = asyncio.run(server.call_tool("save_graph", {"file_path": graph}))
                if save_result.get("success"):
                    console.print("[green]✓[/green] Graph saved")
                else:
                    console.print(f"[red]✗[/red] Failed to save: {save_result.get('error')}")
        else:
            console.print("[red]✗[/red] Repair failed")

    # Exit with error code if validation failed
    if not validation_result.is_valid and not repair:
        raise SystemExit(1)


@cli.command()
@click.argument("directory", type=click.Path(exists=True))
@click.option(
    "--pattern",
    "-p",
    multiple=True,
    default=["**/*.py"],
    help="Glob pattern for files to include",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    help="Output in JSON format",
)
def benchmark(
    directory: str,
    pattern: tuple[str, ...],
    output_json: bool,
) -> None:
    """Run performance benchmark on a directory.

    Measures indexing and parsing performance metrics.

    Examples:

        magatama benchmark ./src

        magatama benchmark ./src --pattern "**/*.py" --json
    """
    import json as json_module

    from magatama_core.application.services import measure_indexing_performance

    dir_path = Path(directory).resolve()

    if not output_json:
        console.print(f"[blue]Running benchmark on:[/blue] {dir_path}")
        console.print(f"  Patterns: {', '.join(pattern)}")
        console.print()

    # Run benchmark
    metrics = measure_indexing_performance(
        directory=dir_path,
        patterns=list(pattern),
    )

    if output_json:
        console.print(json_module.dumps(metrics, indent=2, ensure_ascii=False))
    else:
        # Human-readable output
        console.print("[bold]Performance Metrics[/bold]\n")

        table = Table()
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green", justify="right")

        table.add_row("Files parsed", str(metrics["files_parsed"]))
        table.add_row("Entities extracted", str(metrics["entities_extracted"]))
        table.add_row("Relationships extracted", str(metrics["relationships_extracted"]))
        table.add_row("Total time", f"{metrics['total_time_ms']:.1f} ms")
        table.add_row("Time per file", f"{metrics['time_per_file_ms']:.2f} ms")
        table.add_row("Throughput", f"{metrics['files_per_second']:.1f} files/sec")
        table.add_row("Entities per file", f"{metrics['entities_per_file']:.1f}")

        console.print(table)


@cli.command()
@click.argument("directory", type=click.Path(exists=True))
@click.option(
    "--pattern",
    "-p",
    multiple=True,
    default=["**/*.py", "**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx", "**/*.rs", "**/*.go"],
    help="Glob pattern for files to watch",
)
@click.option(
    "--exclude",
    "-e",
    multiple=True,
    default=["**/node_modules/**", "**/__pycache__/**", "**/.git/**"],
    help="Glob pattern for files to exclude",
)
@click.option(
    "--debounce",
    "-d",
    type=float,
    default=1.0,
    help="Debounce delay in seconds (default: 1.0)",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(),
    default=None,
    help="Path to save knowledge graph (auto-save on changes)",
)
@click.pass_context
def watch(
    ctx: click.Context,
    directory: str,
    pattern: tuple[str, ...],
    exclude: tuple[str, ...],
    debounce: float,
    output: str | None,
) -> None:
    """Watch directory for changes and update knowledge graph.

    Monitors DIRECTORY for file changes and automatically re-indexes
    modified files using incremental parsing.

    Press Ctrl+C to stop watching.

    Examples:

        magatama watch ./src

        magatama watch ./src --pattern "**/*.py" --debounce 2.0

        magatama watch ./src --output ./graph.json
    """
    import asyncio
    import signal
    import time
    from datetime import datetime

    try:
        from watchdog.events import FileSystemEvent, FileSystemEventHandler
        from watchdog.observers import Observer
    except ImportError:
        console.print("[red]✗[/red] watchdog package is required for watch command")
        console.print("  Install with: pip install watchdog")
        raise SystemExit(1) from None

    server: MagatamaMcpServer = ctx.obj["server"]
    dir_path = Path(directory).resolve()

    # Initial parse
    console.print(f"[blue]Initial parsing of:[/blue] {dir_path}")
    result = asyncio.run(
        server.call_tool(
            "incremental_parse",
            {
                "directory": str(dir_path),
                "patterns": list(pattern),
                "exclude_patterns": list(exclude),
            },
        )
    )
    console.print(
        f"[green]✓[/green] Parsed {result['files_processed']} files, "
        f"{result['total_entities']} entities"
    )

    # Track pending changes for debouncing
    pending_changes: dict[str, float] = {}
    last_process_time = time.time()

    class ChangeHandler(FileSystemEventHandler):
        """Handler for file system events."""

        def _should_process(self, path: str) -> bool:
            """Check if file matches patterns and not excluded."""
            import fnmatch

            rel_path = str(Path(path).relative_to(dir_path))

            # Check exclude patterns first
            for exc in exclude:
                if fnmatch.fnmatch(rel_path, exc) or fnmatch.fnmatch(Path(path).name, exc):
                    return False

            # Check include patterns
            for pat in pattern:
                if fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(
                    Path(path).name, pat.split("/")[-1]
                ):
                    return True
            return False

        def on_any_event(self, event: FileSystemEvent) -> None:
            if event.is_directory:
                return
            src_path = (
                event.src_path.decode("utf-8")
                if isinstance(event.src_path, bytes)
                else event.src_path
            )
            if not self._should_process(src_path):
                return
            pending_changes[src_path] = time.time()

    def process_changes() -> None:
        """Process pending changes after debounce."""
        nonlocal last_process_time

        now = time.time()
        if not pending_changes:
            return

        # Check if enough time has passed since last change
        oldest_change = min(pending_changes.values())
        if now - oldest_change < debounce:
            return

        # Process changes
        console.print(f"\n[yellow]Detected changes in {len(pending_changes)} file(s)[/yellow]")
        pending_changes.clear()

        result = asyncio.run(
            server.call_tool(
                "incremental_parse",
                {
                    "directory": str(dir_path),
                    "patterns": list(pattern),
                    "exclude_patterns": list(exclude),
                },
            )
        )

        timestamp = datetime.now().strftime("%H:%M:%S")
        console.print(
            f"[{timestamp}] [green]✓[/green] "
            f"Processed: {result['files_processed']}, "
            f"Skipped: {result['files_skipped']}, "
            f"Removed: {result['files_removed']}"
        )

        # Auto-save if output specified
        if output:
            save_result = asyncio.run(server.call_tool("save_graph", {"file_path": output}))
            if save_result["success"]:
                console.print(f"[{timestamp}] [blue]💾[/blue] Saved to {output}")

        last_process_time = now

    # Setup file watcher
    event_handler = ChangeHandler()
    observer = Observer()
    observer.schedule(event_handler, str(dir_path), recursive=True)

    # Handle Ctrl+C gracefully
    running = True

    def signal_handler(sig, frame):
        nonlocal running
        running = False
        console.print("\n[yellow]Stopping watch...[/yellow]")

    signal.signal(signal.SIGINT, signal_handler)

    observer.start()
    console.print("\n[bold green]Watching for changes...[/bold green]")
    console.print(f"  Directory: {dir_path}")
    console.print(f"  Patterns: {', '.join(pattern)}")
    console.print(f"  Debounce: {debounce}s")
    console.print("\nPress Ctrl+C to stop\n")

    try:
        while running:
            process_changes()
            time.sleep(0.1)
    finally:
        observer.stop()
        observer.join()
        console.print("[green]✓[/green] Watch stopped")


@cli.command()
@click.argument("workspace", type=click.Path(exists=True))
@click.option(
    "--interval",
    "-i",
    type=float,
    default=300.0,
    help="Seconds between patrol passes (default: 300)",
)
@click.option(
    "--once",
    is_flag=True,
    help="Run a single patrol pass and exit",
)
@click.option(
    "--depth",
    "-d",
    type=int,
    default=3,
    help="Impact analysis depth (default: 3)",
)
@click.option(
    "--max-analyzed",
    "-n",
    type=int,
    default=10,
    help="Max changed symbols to analyze per pass (default: 10)",
)
@click.option(
    "--no-log",
    is_flag=True,
    help="Do not append findings to .comp/history",
)
def patrol(
    workspace: str,
    interval: float,
    once: bool,
    depth: int,
    max_analyzed: int,
    no_log: bool,
) -> None:
    """Patrol a comP-indexed workspace and leave notes on changes.

    Periodically re-reads WORKSPACE/.comp/index.db, diffs it against the
    previous pass, runs impact/quality analysis on changed symbols, and
    appends a summary to .comp/history so the next AI session's
    session_recall picks up what changed.

    The first pass records a baseline without analyzing.

    Examples:

        magatama patrol .

        magatama patrol e:/dev/myproject --interval 600

        magatama patrol . --once --no-log
    """
    import time
    from datetime import datetime

    from magatama_core.application.usecases.patrol_usecase import PatrolUseCase

    usecase = PatrolUseCase(max_analyzed=max_analyzed, impact_depth=depth)

    def run_pass() -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        report = usecase.execute(workspace, log_history=not no_log)
        if not report.success:
            console.print(f"[{timestamp}] [red]✗[/red] {'; '.join(report.errors)}")
            return
        if report.baseline:
            console.print(f"[{timestamp}] [blue]基準スナップショットを保存しました[/blue]")
            return
        if not report.changed:
            console.print(f"[{timestamp}] 変更なし")
            return
        if report.constraint_hits:
            console.print(f"[{timestamp}] [red]変更検知（制約対象を含む）[/red]")
        else:
            console.print(f"[{timestamp}] [yellow]変更検知[/yellow]")
        console.print(f"  {PatrolUseCase.format_summary(report)}")
        if report.history_file:
            console.print(f"  [blue]💾[/blue] {report.history_file}")
        for error in report.errors:
            console.print(f"  [red]![/red] {error}")

    if once:
        run_pass()
        return

    console.print(f"[bold green]Patrolling:[/bold green] {workspace} (interval: {interval}s)")
    console.print("Press Ctrl+C to stop\n")
    try:
        while True:
            run_pass()
            time.sleep(interval)
    except KeyboardInterrupt:
        console.print("\n[green]✓[/green] Patrol stopped")


def main() -> None:
    """Main entry point."""
    # On Windows the legacy console defaults to a locale codec (e.g. cp932),
    # which cannot encode characters like "•" (U+2022) or "勾玉" and makes
    # Rich raise UnicodeEncodeError. Force UTF-8 output so the CLI renders
    # consistently across platforms.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass
    cli()


if __name__ == "__main__":
    main()
