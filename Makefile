# Realtime Voice Agent — common tasks.  Windows without make: run the commands shown after each target.
PY ?= python

.PHONY: help install install-cli check deploy-agent run cli test-voice test lint

help:
	@echo "install       pip install -r requirements.txt"
	@echo "check         pre-flight: config, Entra token, agent + Voice Live metadata"
	@echo "deploy-agent  create a new version of the Foundry agent from agent/voice-agent.yaml"
	@echo "run           start the web UI on http://HOST:PORT"
	@echo "cli           terminal client (PyAudio, local mic)"
	@echo "test-voice    headless end-to-end test with WAV files, recorded (WAV=\"a.wav b.wav\")"
	@echo "test          unit tests (no Azure access needed)"

install:
	$(PY) -m pip install -r requirements.txt

install-cli:
	$(PY) -m pip install -r requirements-cli.txt

check:
	$(PY) scripts/check_setup.py

deploy-agent:
	$(PY) scripts/deploy_agent.py

run:
	PYTHONPATH=src $(PY) -m voicelive_app

cli:
	$(PY) cli/console_client.py

test-voice:
	$(PY) scripts/test_conversation.py $(WAV)

test:
	$(PY) -m pytest -q

lint:
	$(PY) -m ruff check src scripts cli tests
