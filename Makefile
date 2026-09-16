.PHONY: test runtime-test pilot

test:
	python -m pytest

runtime-test:
	PYTHONPATH=src python -m pytest tests

pilot:
	PYTHONPATH=artifact python -m pact_artifact.pact.cli.pilot --method $(METHOD) --output-root artifact/runs/raw
