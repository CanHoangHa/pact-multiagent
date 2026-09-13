.PHONY: test pilot

test:
	python -m pytest

pilot:
	PYTHONPATH=artifact/src python -m pact.cli.pilot --method $(METHOD) --output-root artifact/runs/raw
