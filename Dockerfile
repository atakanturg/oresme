# DRAFT. Pin versions/digests before publishing. Headless: no GUI KiCad/FreeCAD; kicad-cli + ngspice + PrusaSlicer CLI.
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
    ngspice kicad prusa-slicer libgl1 libglu1-mesa libxrender1 git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/oresme
COPY pyproject.toml README.md ./
COPY src ./src
COPY knowledge ./knowledge
RUN pip install --no-cache-dir ".[cad,sim]"
RUN useradd -m oresme
USER oresme
WORKDIR /work
# No API keys baked in. Pass provider creds at run time; run with --network none for agent-authored code (see docs/DISTRIBUTION.md).
ENTRYPOINT ["oresme"]
CMD ["doctor"]
