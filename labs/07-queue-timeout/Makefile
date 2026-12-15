RUN ?= 1
MS ?= 150

.PHONY: run control down

run:
	bash ./run-experiment.sh "$(RUN)" "$(MS)"

control:
	bash ./run-experiment.sh "$(RUN)" 0

down:
	docker compose --profile client -f ../05-retry-storm-metastability/docker-compose.yml down --remove-orphans
