.DEFAULT_GOAL := run
.PHONY: run start test help

run start:
	./start.sh

test:
	@if [ ! -x backend/.venv/bin/python ]; then \
		echo "No project virtual environment yet. Run make first to set it up." >&2; \
		exit 1; \
	fi
	cd backend && .venv/bin/python -m pytest -q

help:
	@echo "make        Start backend and frontend"
	@echo "make run    Start backend and frontend"
	@echo "make test   Run the backend test suite in backend/.venv"
