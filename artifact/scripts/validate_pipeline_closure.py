"""CLI entry point for the read-only full pipeline closure validator."""

from pact_artifact.data.benchmark.concurrent_swe.validate_pipeline_closure import main


if __name__ == "__main__":
    raise SystemExit(main())
