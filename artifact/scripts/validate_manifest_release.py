"""CLI wrapper for the read-only manifest release validator."""

from pact_artifact.data.benchmark.concurrent_swe.validate_manifest_release import main


if __name__ == "__main__":
    raise SystemExit(main())
