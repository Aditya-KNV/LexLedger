.PHONY: setup up down test release smoke contracts

setup:
	python3 scripts/dev_secrets.py
	python3 corpus-seed/build.py .corpus-repo

up: setup
	docker compose up -d --build --wait

down:
	docker compose --profile monitoring down

test:
	bash scripts/ci/test.sh

release:
	python3 scripts/corpus_release.py --tag $(TAG)

smoke:
	python3 scripts/smoke_test.py --require-corpus

contracts:
	python scripts/export_contracts.py
