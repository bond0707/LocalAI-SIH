# Runtime operations use only pre-staged images. Build separately on a staging host.
.PHONY: local start install stop remove preflight check build startAndBuild update
local:
	sh backend/start.sh

start install:
	docker compose up -d --no-build --pull never

stop:
	docker compose stop

remove:
	docker compose down

preflight:
	backend/.venv/bin/python -B scripts/check-offline.py

check:
	docker compose config --quiet
	backend/.venv/bin/python -m unittest discover -s backend/test
	npm run test:frontend -- --run

build:
	npm run build
	docker compose build open-webui gateway

startAndBuild: build start

update:
	sh docker-update-models.sh
