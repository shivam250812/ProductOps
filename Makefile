.PHONY: install check test models discover fetch extract gate composio slice all clean-out

PY := .venv/bin/python
FILTER ?=
SLICE  ?= slack stripe google-ads amazon-sp-api fanbasis

# macOS system python3 is 3.9, which is where the module-level-asyncio-primitive
# footgun lives (see common._robots_lock). Prefer a modern interpreter.
BOOTSTRAP_PY := $(shell command -v python3.13 || command -v python3.12 || \
                       command -v python3.11 || command -v python3)

install:
	@echo "bootstrapping venv with $(BOOTSTRAP_PY)"
	$(BOOTSTRAP_PY) -m venv .venv
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -r requirements.txt
	@echo "ok. now: cp .env.example .env && \$$EDITOR .env"

# Live validation: makes one real call per service and checks the configured
# model slugs against OpenRouter's catalogue. Presence != validity — a typo'd
# key is non-empty, and a wrong model slug is a silent 404 at request time.
check:
	@test -s .env || (echo "!! .env is missing or EMPTY (0 bytes). cp .env.example .env and fill it in."; exit 1)
	$(PY) preflight.py

# Proves the evidence gate rejects invented/paraphrased quotes. No keys needed.
test:
	$(PY) test_gate.py

models:
	$(PY) tools_models.py $(FILTER)

discover: ; $(PY) s1_discover.py
fetch:    ; $(PY) s2_fetch.py
baseline: ; $(PY) s0_baseline.py
extract:  ; $(PY) s3_extract.py
gate:     ; $(PY) s4_gate.py
refute:   ; $(PY) s5_refute.py
composio: ; $(PY) s6_composio.py
browser:  ; $(PY) s7_browser_check.py
analyze:  ; $(PY) analyze.py
build:    ; $(PY) build_page.py

# 5 apps end to end — deliberately includes a known trap (google-ads),
# a JS-walled doc site (amazon-sp-api) and an obscure one (fanbasis).
slice:
	$(PY) s1_discover.py $(SLICE)
	$(PY) s2_fetch.py   $(SLICE)
	$(PY) s0_baseline.py $(SLICE)
	$(PY) s3_extract.py $(SLICE)
	$(PY) s4_gate.py    $(SLICE)
	$(PY) s5_refute.py  $(SLICE)
	$(PY) s7_browser_check.py $(SLICE)
	$(PY) analyze.py
	$(PY) build_page.py

all: discover fetch baseline extract gate refute browser composio analyze build

clean-out:
	rm -rf out
	@echo "cleared out/ (cache/ kept — it is the evidence trail)"
