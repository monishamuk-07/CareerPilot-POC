"""Operator commands. Run from the ``backend`` folder:

    python -m app.cli ingest-jobs                  # all configured sources, synchronously
    python -m app.cli ingest-jobs --source lever   # one source (repeat --source for more)
    python -m app.cli list-sources                 # which sources are configured
    python -m app.cli set-admin ada@example.com    # allow a user to trigger ingestion in the UI
    python -m app.cli set-admin ada@example.com --revoke
    python -m app.cli embed-jobs                   # embed listed jobs whose embedding is missing or stale
    python -m app.cli match-user ada@example.com   # recalculate one user's matches now, synchronously
"""

import argparse
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import configure_logging
from app.job_sources.registry import PROVIDER_NAMES, build_providers
from app.models.job_ingestion_run import RunTrigger
from app.models.job_match import MatchRunTrigger
from app.models.user import User
from app.rag.embeddings import EmbeddingError
from app.services.embedding_service import EmbeddingService
from app.services.job_ingestion import JobIngestionService
from app.services.job_service import JobService
from app.services.match_runtime import get_match_runtime
from app.services.matching_service import MatchRunner, ProfileNotReadyError, request_refresh


def _ingest(sources: list[str]) -> int:
    settings = get_settings()
    providers = build_providers(settings)
    service = JobIngestionService(get_session_factory(), settings, providers)
    outcomes = service.run(sources or None, RunTrigger.CLI)
    exit_code = 0
    for outcome in outcomes:
        stats = ", ".join(f"{name}={value}" for name, value in outcome.stats.items() if value)
        print(f"{outcome.source:<11} {outcome.status:<16} {stats}")
        if outcome.status not in {"succeeded", "partial", "not_configured"}:
            exit_code = 1
    return exit_code


def _list_sources() -> int:
    for provider in build_providers(get_settings()).values():
        state = "configured" if provider.is_configured() else "not configured"
        feeds = ", ".join(feed.label for feed in provider.feeds()) if provider.is_configured() else ""
        print(f"{provider.name:<11} {state:<15} {feeds}")
    return 0


def _set_admin(email: str, revoke: bool) -> int:
    with get_session_factory()() as session:
        user = session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            print("No user with that email address.", file=sys.stderr)
            return 1
        user.is_admin = not revoke
        session.commit()
    print("Operator access revoked." if revoke else "Operator access granted.")
    return 0


def _embed_jobs() -> int:
    runtime = get_match_runtime()
    with runtime.session_factory() as session:
        try:
            stats = EmbeddingService(session, runtime.provider()).ensure_job_embeddings(
                [JobService(session, now=runtime.now()).listed_condition()]
            )
        except EmbeddingError as exc:
            print(f"Embedding failed ({exc.code}): {exc.message}", file=sys.stderr)
            return 1
    print(f"Checked {stats.checked} listed jobs, embedded {stats.embedded}.")
    return 0


def _match_user(email: str) -> int:
    runtime = get_match_runtime()
    with runtime.session_factory() as session:
        user = session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            print("No user with that email address.", file=sys.stderr)
            return 1
        try:
            run, created = request_refresh(session, runtime, user, MatchRunTrigger.CLI)
        except ProfileNotReadyError:
            print("That user's profile has nothing to match yet.", file=sys.stderr)
            return 1
        if not created:
            print("A refresh for that user is already queued or running.", file=sys.stderr)
            return 1
        run_id = run.id
    outcome = MatchRunner(runtime).process(run_id, final_attempt=True)
    print(f"Match refresh {outcome.status}" + (f" ({outcome.error_code})" if outcome.error_code else ""))
    return 0 if outcome.status == "succeeded" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="CareerPilot operator commands")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest-jobs", help="Fetch jobs from configured sources now")
    ingest.add_argument("--source", action="append", choices=PROVIDER_NAMES, default=[])
    commands.add_parser("list-sources", help="Show which job sources are configured")
    admin = commands.add_parser("set-admin", help="Grant or revoke operator access")
    admin.add_argument("email")
    admin.add_argument("--revoke", action="store_true")
    commands.add_parser("embed-jobs", help="Embed listed jobs for matching")
    match_user = commands.add_parser("match-user", help="Recalculate one user's job matches now")
    match_user.add_argument("email")
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level)
    if args.command == "ingest-jobs":
        return _ingest(args.source)
    if args.command == "list-sources":
        return _list_sources()
    if args.command == "embed-jobs":
        return _embed_jobs()
    if args.command == "match-user":
        return _match_user(args.email)
    return _set_admin(args.email, args.revoke)


if __name__ == "__main__":
    raise SystemExit(main())
