.PHONY: test pilot

test:
	python -m pytest

pilot:
	PYTHONPATH=artifact python -m pact_artifact.pact.cli.pilot --method $(METHOD) --output-root artifact/runs/raw
