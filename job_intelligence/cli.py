"""
CLI entry point for Job Intelligence Platform.
"""
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from rich.panel import Panel
from rich import print as rprint

from .config import get_settings, Settings, ScrapingConfig, Environment
from .models import Company, JobSource, CompanySize, FundingStage, Industry
from .orchestrator import get_orchestrator, get_scheduler, JobOrchestrator, OrchestratorMode
from .infrastructure.database import get_database, close_database
from .api.main import app as fastapi_app

app = typer.Typer(
    name="job-intelligence",
    help="Enterprise Job Intelligence Platform - Distributed, AI-powered, Real-time",
    add_completion=False,
)
console = Console()


# ============================================================================
# GLOBAL STATE
# ============================================================================

_state = {"orchestrator": None, "settings": None}


def get_orch() -> JobOrchestrator:
    if _state["orchestrator"] is None:
        raise typer.Exit("Orchestrator not initialized. Run 'job-intelligence init' first.")
    return _state["orchestrator"]


# ============================================================================
# COMMANDS
# ============================================================================

@app.command()
def init(
    environment: Environment = typer.Option(Environment.DEVELOPMENT, "--env", "-e", help="Environment"),
    config_file: Optional[Path] = typer.Option(None, "--config", "-c", help="Config file path"),
):
    """Initialize the platform."""
    if config_file:
        settings = Settings.model_validate_json(config_file.read_text())
    else:
        settings = get_settings()
    
    settings.environment = environment
    _state["settings"] = settings
    
    console.print(Panel.fit(
        f"[bold green]Job Intelligence Platform[/bold green]\n"
        f"Environment: [cyan]{environment.value}[/cyan]\n"
        f"Version: [cyan]{settings.version}[/cyan]",
        title="Initialization",
    ))


@app.command()
async def scrape(
    mode: OrchestratorMode = typer.Option(OrchestratorMode.FULL, "--mode", "-m", help="Scraping mode"),
    company_limit: Optional[int] = typer.Option(None, "--limit", "-l", help="Limit companies"),
    companies_file: Optional[Path] = typer.Option(None, "--companies", "-f", help="Companies JSON file"),
):
    """Run scraping job."""
    orchestrator = await get_orchestrator()
    
    # Load companies if file provided
    if companies_file:
        companies_data = json.loads(companies_file.read_text())
        await _load_companies(companies_data)
    
    console.print(Panel.fit(
        f"[bold]Starting {mode.value} scrape[/bold]\n"
        f"Company limit: {company_limit or 'unlimited'}",
        title="Scraping",
    ))
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("Scraping...", total=None)
        
        if mode == OrchestratorMode.FULL:
            run = await orchestrator.run_full_scrape(company_limit)
        elif mode == OrchestratorMode.INCREMENTAL:
            run = await orchestrator.run_incremental_scrape()
        elif mode == OrchestratorMode.DISCOVERY:
            run = await orchestrator.run_discovery([])
        elif mode == OrchestratorMode.ENRICHMENT:
            run = await orchestrator.run_enrichment()
        
        progress.update(task, completed=True)
    
    _print_run_results(run)


@app.command()
async def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="Host to bind"),
    port: int = typer.Option(8000, "--port", "-p", help="Port to bind"),
    workers: int = typer.Option(1, "--workers", "-w", help="Number of workers"),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload"),
):
    """Start the API server."""
    import uvicorn
    
    console.print(Panel.fit(
        f"[bold]Starting API Server[/bold]\n"
        f"Host: [cyan]{host}[/cyan]\n"
        f"Port: [cyan]{port}[/cyan]\n"
        f"Workers: [cyan]{workers}[/cyan]",
        title="Server",
    ))
    
    uvicorn.run(
        "job_intelligence.api.main:app",
        host=host,
        port=port,
        workers=workers,
        reload=reload,
    )


@app.command()
async def scheduler(
    action: str = typer.Argument(..., help="Action: start, stop, status"),
):
    """Manage the scraping scheduler."""
    scheduler = await get_scheduler()
    
    if action == "start":
        await scheduler.start()
        console.print("[green]Scheduler started[/green]")
    elif action == "stop":
        await scheduler.stop()
        console.print("[yellow]Scheduler stopped[/yellow]")
    elif action == "status":
        console.print("[blue]Scheduler status: running[/blue]" if scheduler._running else "[red]Scheduler status: stopped[/red]")
    else:
        console.print(f"[red]Unknown action: {action}[/red]")


@app.command()
async def companies(
    action: str = typer.Argument(..., help="Action: list, add, remove, import"),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="Companies JSON file"),
    domain: Optional[str] = typer.Option(None, "--domain", "-d", help="Company domain"),
):
    """Manage companies."""
    db = await get_database()
    from .infrastructure.database import CompanyRepository
    repo = CompanyRepository(db)
    
    if action == "list":
        companies = await repo.get_active_companies()
        table = Table(title="Companies")
        table.add_column("Name", style="cyan")
        table.add_column("Domain", style="green")
        table.add_column("ATS", style="yellow")
        table.add_column("Status", style="magenta")
        table.add_column("Last Scraped", style="blue")
        
        for c in companies:
            table.add_row(
                c.name,
                c.domain,
                c.ats_platform.value,
                "Active" if c.active else "Inactive",
                c.last_scraped_at.isoformat() if c.last_scraped_at else "Never",
            )
        
        console.print(table)
    
    elif action == "import" and file:
        companies_data = json.loads(file.read_text())
        await _load_companies(companies_data)
        console.print(f"[green]Imported {len(companies_data)} companies[/green]")
    
    elif action == "add" and domain:
        # Interactive add
        name = typer.prompt("Company name")
        company = Company(
            name=name,
            domain=domain,
            career_url=typer.prompt("Career URL", default=""),
            ats_platform=JobSource(typer.prompt("ATS Platform", default="unknown")),
        )
        await repo.create(company)
        console.print(f"[green]Added company: {name}[/green]")
    
    elif action == "remove" and domain:
        company = await repo.get_by_domain(domain)
        if company:
            await repo.update(company.id, {"active": False})
            console.print(f"[yellow]Deactivated company: {domain}[/yellow]")
        else:
            console.print(f"[red]Company not found: {domain}[/red]")


@app.command()
async def jobs(
    action: str = typer.Argument(..., help="Action: search, stats, export"),
    query: str = typer.Option("", "--query", "-q", help="Search query"),
    company: Optional[str] = typer.Option(None, "--company", "-c", help="Filter by company"),
    location: Optional[str] = typer.Option(None, "--location", "-l", help="Filter by location"),
    remote: bool = typer.Option(False, "--remote", "-r", help="Remote only"),
    page: int = typer.Option(1, "--page", "-p", help="Page number"),
    page_size: int = typer.Option(20, "--page-size", "-s", help="Page size"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Output file"),
):
    """Search and manage jobs."""
    db = await get_database()
    from .infrastructure.database import JobRepository
    repo = JobRepository(db)
    
    if action == "search":
        filters = {
            "query": query,
            "company": company,
            "location": location,
            "remote_policy": "remote" if remote else None,
        }
        
        jobs, total = await repo.search(filters, page=page, page_size=page_size)
        
        table = Table(title=f"Jobs (Total: {total})")
        table.add_column("Title", style="cyan", max_width=40)
        table.add_column("Company", style="green", max_width=20)
        table.add_column("Location", style="yellow", max_width=20)
        table.add_column("Type", style="magenta")
        table.add_column("Level", style="blue")
        table.add_column("Remote", style="cyan")
        table.add_column("Salary", style="green")
        
        for j in jobs:
            table.add_row(
                j.title[:38] + ".." if len(j.title) > 40 else j.title,
                j.company[:18] + ".." if len(j.company) > 20 else j.company,
                j.location.raw[:18] + ".." if len(j.location.raw) > 20 else j.location.raw,
                j.job_type.value,
                j.experience_level.value,
                "✓" if j.is_remote else "",
                j.salary.formatted[:15] if j.salary.formatted != "Not specified" else "",
            )
        
        console.print(table)
        console.print(f"Page {page} of {(total + page_size - 1) // page_size}")
    
    elif action == "stats":
        stats = await repo.get_stats()
        console.print(Panel.fit(json.dumps(stats, indent=2, default=str), title="Job Statistics"))
    
    elif action == "export":
        filters = {"query": query, "company": company}
        jobs, _ = await repo.search(filters, page=1, page_size=10000)
        
        if output:
            data = [j.model_dump() for j in jobs]
            output.write_text(json.dumps(data, indent=2, default=str))
            console.print(f"[green]Exported {len(jobs)} jobs to {output}[/green]")
        else:
            console.print(json.dumps([j.model_dump() for j in jobs], indent=2, default=str))


@app.command()
async def db(
    action: str = typer.Argument(..., help="Action: migrate, seed, reset, status"),
):
    """Database management."""
    db = await get_database()
    
    if action == "migrate":
        await db.create_tables()
        console.print("[green]Tables created[/green]")
    
    elif action == "reset":
        if typer.confirm("This will delete all data. Continue?"):
            await db.drop_tables()
            await db.create_tables()
            console.print("[yellow]Database reset[/yellow]")
    
    elif action == "status":
        health = await db.health_check()
        console.print(Panel.fit(json.dumps(health, indent=2), title="Database Status"))


@app.command()
def config(
    show: bool = typer.Option(False, "--show", help="Show current config"),
    env: bool = typer.Option(False, "--env", help="Show environment variables"),
):
    """Configuration management."""
    settings = get_settings()
    
    if show:
        console.print(Panel.fit(
            json.dumps(settings.model_dump(), indent=2, default=str),
            title="Configuration",
        ))
    
    if env:
        import os
        env_vars = {k: v for k, v in os.environ.items() if k.startswith("JOB_")}
        console.print(Panel.fit(
            json.dumps(env_vars, indent=2),
            title="Environment Variables",
        ))


@app.command()
def version():
    """Show version information."""
    settings = get_settings()
    console.print(Panel.fit(
        f"[bold]Job Intelligence Platform[/bold]\n"
        f"Version: [cyan]{settings.version}[/cyan]\n"
        f"Environment: [cyan]{settings.environment.value}[/cyan]\n"
        f"Python: [cyan]{sys.version.split()[0]}[/cyan]",
        title="Version Info",
    ))


# ============================================================================
# HELPERS
# ============================================================================

async def _load_companies(companies_data: List[Dict]):
    """Load companies from data into database."""
    db = await get_database()
    from .infrastructure.database import CompanyRepository
    repo = CompanyRepository(db)
    
    for data in companies_data:
        company = Company(
            name=data.get("name", ""),
            domain=data.get("domain", ""),
            career_url=data.get("career_url", ""),
            ats_platform=JobSource(data.get("ats_platform", "unknown")),
            ats_config=data.get("ats_config", {}),
            industry=[Industry(i) for i in data.get("industry", [])],
            size=CompanySize(data.get("size", "unknown")),
            funding_stage=FundingStage(data.get("funding_stage", "unknown")),
            tags=data.get("tags", []),
            description=data.get("description", ""),
        )
        
        # Check if exists
        existing = await repo.get_by_domain(company.domain)
        if existing:
            await repo.update(existing.id, company.model_dump())
        else:
            await repo.create(company)


def _print_run_results(run):
    """Print scraping run results."""
    table = Table(title=f"Scraping Run: {run.name}")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    
    table.add_row("Status", run.status.value)
    table.add_row("Companies Total", str(run.companies_total))
    table.add_row("Companies Completed", str(run.companies_completed))
    table.add_row("Companies Failed", str(run.companies_failed))
    table.add_row("Jobs Found", str(run.jobs_found))
    table.add_row("Jobs New", str(run.jobs_new))
    table.add_row("Jobs Updated", str(run.jobs_updated))
    table.add_row("Duration (s)", f"{run.duration_seconds:.1f}")
    table.add_row("Success Rate", f"{run.success_rate:.1%}")
    
    console.print(table)
    
    if run.errors:
        console.print("\n[red]Errors:[/red]")
        for error in run.errors:
            console.print(f"  • {error}")


# ============================================================================
# ASYNC WRAPPER
# ============================================================================

def async_command(f):
    """Decorator to run async commands."""
    def wrapper(*args, **kwargs):
        return asyncio.run(f(*args, **kwargs))
    return wrapper


# Apply async wrapper to async commands
for cmd_name in ["scrape", "scheduler", "companies", "jobs", "db"]:
    if cmd_name in app.registered_commands:
        cmd = app.registered_commands[cmd_name]
        cmd.callback = async_command(cmd.callback)


# ============================================================================
# ENTRY POINT
# ============================================================================

if __name__ == "__main__":
    app()