.PHONY: test pilot

test:
	python -m pytest

pilot:
	PYTHONPATH=src python -m pact.cli.pilot --method $(METHOD)
