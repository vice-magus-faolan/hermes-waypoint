# Unmodified official Hermes; dependencies selected by its committed lock.
FROM python:3.14-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates build-essential
ARG HERMES_TAG=v0.23.3
ARG HERMES_COMMIT=caafe5389ae585ef77387a962aee05b1bcf17029
WORKDIR /opt/hermes
ENV HERMES_RUNTIME_DIR=/opt/hermes/tools
# Native enable builds Hermes in isolation, even for a dependency-free plugin.
# Prepare its pinned pyproject build requirements in PM's payload seed cache;
# pm.packages seeds this into each fresh home's writable operation cache.
# This preparation environment is never selected or placed on the test PATH.
# Set ownership in the build layer to avoid copying the uv cache into a second layer.
RUN git clone --depth 1 --branch "$HERMES_TAG" https://github.com/NousResearch/hermes-agent.git /opt/hermes \
    && test "$(git rev-parse HEAD)" = "$HERMES_COMMIT" \
    && python -m pm.build_env --source /opt/hermes --export-requirements /opt/requirements.txt --cache /opt/hermes/uv-cache \
    && python -m pm.build_env --source /opt/hermes --requirements /opt/requirements.txt \
       --lock /opt/hermes/uv.lock --out /opt/runtime --cache /opt/hermes/uv-cache \
    && ln -s /opt/runtime /opt/hermes/.venv \
    && python -m pm.build_env --requirement setuptools==84.1.0 --requirement wheel==0.48.0 \
       --out /opt/build-backend --cache /opt/hermes/uv-cache \
    && chown -R 65532:65532 /opt/hermes
ENV PATH="/opt/runtime/bin:$PATH" \
    PYTHONPATH=/opt/hermes PYTHONDONTWRITEBYTECODE=1 \
    HOME=/scratch HERMES_HOME=/scratch/hermes TMPDIR=/scratch \
    XDG_CACHE_HOME=/scratch/cache
USER 65532:65532
WORKDIR /source
CMD ["bash", "/source/scripts/verify.sh"]
