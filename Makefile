.PHONY: test runtime-test pilot

test:
	python -m pytest

runtime-test:
	PYTHONPATH=src python -m pytest tests

pilot:
	PYTHONPATH=src python -m pact.cli.pilot --method $(METHOD)
