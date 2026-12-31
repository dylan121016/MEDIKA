# MEDIKA developer commands. Nothing here installs anything globally.
#   make dev    server on 127.0.0.1:8765 (token "dev", vault .dev-vault) + Vite on 127.0.0.1:5173
#   make web    build the interface into server/medika/webdist (commit the result)
#   make test   run the server tests
#   make serve  run the server alone the way the app does (random port and token)

DEV_PORT  ?= 8765
DEV_TOKEN ?= dev
DEV_VAULT ?= $(CURDIR)/.dev-vault

.PHONY: dev demo demo-installed web test test-review test-companion test-android test-sample serve setup

setup:
	cd server && uv sync --all-extras
	cd web && pnpm install --frozen-lockfile

dev:
	@echo "Open http://127.0.0.1:5173  (API: http://127.0.0.1:$(DEV_PORT)/?token=$(DEV_TOKEN))"
	@(cd server && exec uv run --all-extras medika serve --port $(DEV_PORT) --token $(DEV_TOKEN) --vault "$(DEV_VAULT)" --log-level info) & \
	server=$$!; \
	(cd web && MEDIKA_API=http://127.0.0.1:$(DEV_PORT) MEDIKA_TOKEN=$(DEV_TOKEN) exec pnpm dev) & \
	web=$$!; \
	trap 'kill $$server $$web 2>/dev/null; wait' INT TERM EXIT; \
	wait

# Open the random MEDIKA_READY link. Control-C removes the sample family.
demo:
	cd server && uv run --all-extras medika demo

demo-installed:
	cd server && uv run --all-extras medika demo --installed

web:
	cd web && pnpm build

test:
	cd server && uv run --all-extras pytest -q

# Playwright needs Chromium installed (or PW_CHROMIUM), or PW_WEBKIT=1 for WebKit.
test-review: web
	cd server && PYTHONPATH=. uv run --all-extras python ../web/scripts/review.py

test-sample: web
	bash macos/tests/sample-window.sh

test-companion:
	cd server && uv run --all-extras python ../companion/glossary.py --check
	companion/tests.sh --vault

# JDK 21, no Android SDK. Exercise the phone reader and the Mac import queue together.
test-android:
	cd server && uv run --all-extras python ../companion/glossary.py --check
	cd server && uv run --all-extras python ../android/exchange.py

serve:
	cd server && uv run --all-extras medika serve
