.PHONY: install run test lint

install:
	pip install -r requirements-dev.txt

run:
	uvicorn app.main:app --host 0.0.0.0 --port 8080

test:
	pytest -q --cov=app --cov-report=term-missing

lint:
	ruff check app tests
