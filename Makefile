.PHONY: test runtime-test pilot

PYTHON ?= python

test:
	$(PYTHON) -m pytest

runtime-test:
	$(PYTHON) -m pytest artifact/tests

pilot:
	$(PYTHON) -m pact_artifact.pact.cli.pilot --method $(METHOD) --output-root artifact/runs/raw
